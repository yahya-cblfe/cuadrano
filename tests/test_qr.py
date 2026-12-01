"""Official invoice QR codes (VeriFactu / TicketBAI): URL parsing and decoding from a PDF and from a photo."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import qr

VF = "https://www2.agenciatributaria.gob.es/wlpl/TIKE-CONT/ValidarQR?nif=B43752210&numserie=1%2F25A-321&fecha=23-04-2025&importe=567.00"
TB = "https://batuz.eus/QRTBAI/?id=TBAI-B12345674-230425-ABCDEFGHIJK-123&s=A&nf=123&i=121.00&cr=123"


class Interpretar(unittest.TestCase):
    def test_verifactu(self):
        self.assertEqual(qr.interpretar(VF), {"fuente": "VeriFactu", "emisor_nif": "B43752210", "numero": "1/25A-321",
                                              "fecha": "2025-04-23", "total": 567.0})
    def test_ticketbai(self):
        self.assertEqual(qr.interpretar(TB), {"fuente": "TicketBAI", "emisor_nif": "B12345674", "numero": "A123",
                                              "fecha": "2025-04-23", "total": 121.0})
    def test_otros_qr_no_cuentan(self):
        self.assertIsNone(qr.interpretar("https://www.jazztel.com/app"))
        self.assertIsNone(qr.interpretar("WIFI:S:bar;T:WPA;P:1234;;"))


class Decodificar(unittest.TestCase):
    def _qr_png(self, d, texto):
        import qrcode
        p = Path(d) / "qr.png"; qrcode.make(texto).save(p); return p

    def test_desde_pdf(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as d:
            pdf = Path(d) / "f.pdf"; c = canvas.Canvas(str(pdf), pagesize=A4)
            c.drawString(40, 800, "FACTURA E-12345"); c.drawImage(str(self._qr_png(d, VF)), 400, 650, 120, 120); c.save()
            self.assertEqual(qr.leer_qr(pdf)["numero"], "1/25A-321")

    def test_desde_foto(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            foto = Path(d) / "ticket.jpg"
            lienzo = Image.new("RGB", (900, 1200), (245, 242, 235)); lienzo.paste(Image.open(self._qr_png(d, TB)).convert("RGB").resize((300, 300)), (300, 700))
            lienzo.rotate(3, expand=True, fillcolor=(90, 86, 78)).save(foto, quality=80)
            self.assertEqual(qr.leer_qr(foto)["total"], 121.0)

    def test_sin_qr(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.png"; Image.new("RGB", (200, 200), "white").save(f)
            self.assertIsNone(qr.leer_qr(f))


class DobleLecturaYQR(unittest.TestCase):
    MIO = "28842104N"
    A = {"numero": "F-77", "fecha": "14/10/2026", "emisor_nif": "B36143998", "receptor_nif": "28842104N", "base": 100, "iva": 21, "total": 121}

    def test_lecturas_iguales(self):
        from core.motor import diferencias
        self.assertEqual(diferencias(self.A, {**self.A, "numero": "F 77", "fecha": "2026-10-14", "total": "121,00"}), [])
    def test_digitos_cambiados_y_roles(self):
        from core.motor import diferencias
        self.assertEqual(diferencias(self.A, {**self.A, "emisor_nif": "B83809985"}), ["emisor"])   # B38… leído B83…
        cambiado = {**self.A, "emisor_nif": self.A["receptor_nif"], "receptor_nif": self.A["emisor_nif"]}
        self.assertEqual(diferencias(self.A, cambiado), ["emisor", "receptor"])                     # emisor y cliente al revés
        self.assertEqual(diferencias(self.A, {**self.A, "total": 112.0}), ["total"])

    def test_qr_corrige_y_decide_gasto(self):
        from core.motor import aplicar_qr
        d = {**self.A, "emisor_nif": "B83809985", "total": 112.0}
        tipo, cambios = aplicar_qr(d, {"fuente": "VeriFactu", "emisor_nif": "B36143998", "numero": "F-77", "fecha": "2026-10-14", "total": 121.0},
                                   "gasto", self.MIO)
        self.assertEqual((tipo, d["emisor_nif"], d["total"], d["qr"]), ("gasto", "B36143998", 121.0, "VeriFactu"))
        self.assertEqual(sorted(cambios), ["NIF del emisor", "total"])
    def test_qr_con_mi_nif_es_ingreso(self):
        from core.motor import aplicar_qr
        d = {"numero": "2026-9", "fecha": "01/09/2026", "emisor_nif": "B12345674", "receptor_nif": self.MIO, "total": 726}
        tipo, _ = aplicar_qr(d, {"fuente": "VeriFactu", "emisor_nif": self.MIO, "numero": "2026-9", "fecha": "2026-09-01", "total": 726.0},
                             "gasto", self.MIO, "Test Hard")
        self.assertEqual((tipo, d["emisor_nif"], d["receptor_nif"]), ("ingreso", self.MIO, "B12345674"))

class CuadroIVA(unittest.TestCase):
    """hard_35: 'Base imponible 2.468,85' read as 2.668,85 by both readings; the printed per-rate lines give it away."""
    CUADRO = [{"tipo": "21", "base": "172.55", "cuota": "36.24"}, {"tipo": "10", "base": "2296.30", "cuota": "229.63"}]
    MAL = {"numero": "A-0035", "fecha": "29/09/2026", "emisor_nif": "G31269632", "receptor_nif": "28842104N",
           "base": 2668.85, "iva": 265.87, "total": 2934.72}

    def test_cuadro_no_suma(self):
        from core.motor import cuadro_no_suma
        self.assertTrue(cuadro_no_suma(self.MAL, self.CUADRO))
        self.assertFalse(cuadro_no_suma({**self.MAL, "base": 2468.85}, self.CUADRO))
        self.assertFalse(cuadro_no_suma(self.MAL, []))                                       # sin cuadro: nada que comparar
        self.assertFalse(cuadro_no_suma(self.MAL, [{"tipo": 21, "base": 172.55, "cuota": 99}]))   # cuadro mal copiado: no prueba nada
        self.assertFalse(cuadro_no_suma(self.MAL, [{"tipo": 5.2, "base": 100, "cuota": 5.2}]))   # recargo: no es un tipo de IVA

    def test_segunda_lectura_lo_marca_y_las_fotos_jpg_la_tienen(self):
        from unittest import mock
        from core import motor
        with tempfile.TemporaryDirectory() as dd:
            foto = Path(dd) / "f.png"; foto.write_bytes(b"x")
            with mock.patch.object(motor.llm, "extraer", side_effect=[dict(self.MAL), {**self.MAL, "desglose": self.CUADRO}]) as ex:
                d, _ = motor.leer(foto, "28842104N")
        self.assertEqual(ex.call_count, 2)
        self.assertEqual(d["doble_lectura"], "difiere: desglose de IVA")

if __name__ == "__main__": unittest.main()
