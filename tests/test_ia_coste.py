"""Coste de la IA por documento (core.ia_documentos, GET /v1/admin/ia-coste) y filtros gratis antes de la IA
(core.prefiltro): logos/firmas, hojas vacías, escaneos con poco texto, el mismo archivo ya descartado y la regla del NIF
del titular con el texto. Nunca se descarta por la duda; restaurar (forzar) se salta todos los filtros."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import email, io, os, sqlite3, sys, tempfile, unittest
from email import policy
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image
from core import ia_documentos, prefiltro
from core import pipeline as P
from core.db import init_db

MI_NIF = "B12345674"
PROV = "A73577256"
FACTURA = f"FACTURA Nº 2026-15\nProveedor SL {PROV}\nCliente: Mi Empresa SL NIF {MI_NIF}\nBase imponible 100,00\nIVA 21% 21,00\nTOTAL 121,00 €"


def _db():
    c = sqlite3.connect(":memory:"); init_db(c)
    c.execute("INSERT INTO clientes (id, nombre, nif, negocio) VALUES (1, 'Mi Empresa SL', ?, 'diseño')", (MI_NIF,)); c.commit()
    return c


def _png(ruta: Path, w: int, h: int, ruido: bool = False) -> Path:
    im = Image.frombytes("RGB", (w, h), os.urandom(w * h * 3)) if ruido else Image.new("RGB", (w, h), "white")
    im.save(ruta); return ruta


class TextoSinIA(unittest.TestCase):
    def test_factura_con_mi_nif_sigue(self):
        self.assertIsNone(prefiltro.decidir(FACTURA, MI_NIF))

    def test_variantes_del_nif(self):   # ES, guiones, puntos y espacios: sigue siendo tu NIF
        for v in ("ES" + MI_NIF, "ES-B-12.345.674", "b 12345674", "B-12345674"):
            self.assertIsNone(prefiltro.decidir(FACTURA.replace(MI_NIF, v), MI_NIF), v)

    def test_sin_mi_nif(self):
        t = FACTURA.replace(f"NIF {MI_NIF}", "")
        self.assertEqual(prefiltro.decidir(t, MI_NIF)[0], "sin_nif_titular")
        t2 = FACTURA.replace(MI_NIF, "B30115901")
        self.assertEqual(prefiltro.decidir(t2, MI_NIF)[0], "nif_distinto")

    def test_no_parece_factura(self):
        t = "Hola Ana,\nte adjunto las condiciones generales del servicio para que las revises con calma antes de firmar."
        self.assertEqual(prefiltro.decidir(t, MI_NIF)[0], "no_parece_factura")

    def test_por_la_duda_a_la_ia(self):
        self.assertIsNone(prefiltro.decidir("", MI_NIF))                    # escaneo o foto: sin texto
        self.assertIsNone(prefiltro.decidir("Página 1", MI_NIF))            # casi sin texto
        ticket = f"BAR PEPE {PROV}\nFACTURA SIMPLIFICADA T-88\nBase 10,00 IVA 10% 1,00\nTOTAL 11,00"
        self.assertIsNone(prefiltro.decidir(ticket, MI_NIF))                # ticket: no lleva el NIF del cliente

    def test_hoja_vacia_y_docx_sin_senales(self):
        import openpyxl, docx
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "listado.xlsx"; wb = openpyxl.Workbook(); wb.active["A1"] = "hola"; wb.save(x)
            self.assertEqual(prefiltro.revisar(x, MI_NIF)[0], "no_parece_factura")
            w = Path(d) / "acta.docx"; doc = docx.Document()
            doc.add_paragraph("Acta de la reunión de vecinos. Se aprueba pintar la escalera en primavera y revisar el ascensor.")
            doc.save(w)
            self.assertEqual(prefiltro.revisar(w, MI_NIF)[0], "no_parece_factura")
            w2 = Path(d) / "fra.docx"; doc = docx.Document()
            for linea in FACTURA.split("\n"): doc.add_paragraph(linea)
            doc.save(w2)
            self.assertIsNone(prefiltro.revisar(w2, MI_NIF))

    def test_pdf_escaneado_con_pie_de_texto_va_a_la_ia(self):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        with tempfile.TemporaryDirectory() as d:
            img = _png(Path(d) / "scan.png", 600, 800, ruido=True)
            pdf = Path(d) / "scan.pdf"; cv = canvas.Canvas(str(pdf), pagesize=A4)
            cv.drawImage(str(img), 0, 0, *A4); cv.drawString(40, 20, "Documento escaneado con la impresora de la oficina 3B"); cv.save()
            self.assertIsNone(prefiltro.revisar(pdf, MI_NIF))   # 50 caracteres y una imagen a página entera: escaneo
            pdf2 = Path(d) / "texto.pdf"; cv = canvas.Canvas(str(pdf2), pagesize=A4)
            cv.drawString(40, 800, "Boletín de noticias de octubre con las novedades del barrio"); cv.save()
            self.assertEqual(prefiltro.revisar(pdf2, MI_NIF)[0], "no_parece_factura")


class Imagenes(unittest.TestCase):
    def test_logos_y_firmas(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(prefiltro.imagen_basura(_png(Path(d) / "a.png", 120, 40))[0], "imagen_correo")    # diminuta
            self.assertEqual(prefiltro.imagen_basura(_png(Path(d) / "b.png", 400, 300))[0], "imagen_correo")   # pequeña y ligera
            self.assertEqual(prefiltro.imagen_basura(_png(Path(d) / "gmail_ab12cd34_image001.png", 800, 600))[0], "imagen_correo")   # nombre de Outlook
            self.assertEqual(prefiltro.imagen_basura(_png(Path(d) / "imap_x_logo-empresa.jpg", 300, 300))[0], "imagen_correo")

    def test_foto_de_factura_sigue(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(prefiltro.imagen_basura(_png(Path(d) / "tg_123_foto.jpg", 1200, 1600, ruido=True)))
            self.assertIsNone(prefiltro.imagen_basura(_png(Path(d) / "image001.png", 1200, 1600, ruido=True)))   # pesa: no es un logo
            f = Path(d) / "rota.png"; f.write_bytes(b"no es una imagen")
            self.assertIsNone(prefiltro.imagen_basura(f))   # no se sabe: a la IA
            self.assertIsNone(prefiltro.imagen_basura(Path(d) / "x.pdf"))

    def test_inline_en_correo(self):
        buf = io.BytesIO(); Image.new("RGB", (90, 30), "white").save(buf, "PNG")
        m = email.message.EmailMessage(policy=policy.default)
        m.add_attachment(buf.getvalue(), maintype="image", subtype="png", filename="firma.png", disposition="inline")
        parte = next(m.iter_attachments())
        self.assertTrue(prefiltro.inline_basura(parte, "firma.png", buf.getvalue()))
        m2 = email.message.EmailMessage(policy=policy.default)
        m2.add_attachment(buf.getvalue(), maintype="image", subtype="png", filename="ticket.png")   # adjunto normal: lo decide luego
        self.assertFalse(prefiltro.inline_basura(next(m2.iter_attachments()), "ticket.png", buf.getvalue()))


def _leer_con_ia(d, text, tok=(1000, 200)):
    def leer(ruta, nif):
        ia_documentos.anotar_llamada(*tok); return dict(d), text
    return leer


D = {"emisor_nombre": "Proveedor SL", "emisor_nif": PROV, "receptor_nif": MI_NIF, "numero": "2026-15", "fecha": "01/09/2026",
     "base": "100,00", "iva": "21,00", "total": "121,00"}


class CostePorDocumento(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(P, "leer_qr", return_value=None), mock.patch.object(P, "clasificar", return_value="gasto"),
                  mock.patch.object(P.storage, "guardar_fichero"), mock.patch.object(P, "_apuntar_descarte", wraps=P._apuntar_descarte),
                  mock.patch("core.no_detectadas.registrar_descartado")]
        for x in self.p: x.start()

    def tearDown(self):
        for x in reversed(self.p): x.stop()

    def _proc(self, c, nombre, datos: bytes, d=D, text=FACTURA, forzar=False):
        f = self.tmp / nombre; f.write_bytes(datos)
        leer = mock.MagicMock(side_effect=_leer_con_ia(d, text))
        with mock.patch.object(P, "leer", leer):
            r = P.procesar(f, c, 1, origen=None, forzar=forzar, contar=False)
        return r, leer.call_count

    def filas(self, c):
        return c.execute("SELECT source, ext, llamadas, coste, resultado, codigo, etapa FROM ia_documentos ORDER BY ts").fetchall()

    def test_factura_con_ia(self):
        c = _db()
        r, n = self._proc(c, "gmail_ab12cd34_f.png", os.urandom(64))
        self.assertEqual((r, n), ("gasto", 1))
        src, ext, llam, coste, res, cod, etapa = self.filas(c)[0]
        self.assertEqual((src, ext, llam, res, etapa), ("gmail", ".png", 1, "factura", "ia"))
        self.assertGreater(coste, 0)

    def test_descarte_sin_ia_y_el_mismo_archivo_otra_vez(self):
        c = _db()
        with tempfile.TemporaryDirectory() as d:
            logo = _png(Path(d) / "l.png", 200, 60).read_bytes()
        r, n = self._proc(c, "imap_1_logo.png", logo)
        self.assertEqual((r, n), ("descartada", 0))
        self.assertEqual(self.filas(c)[0][2:], (0, 0.0, "no_detectada", "imagen_correo", "prefiltro"))
        # un PDF que la IA lee y descarta (sin tu NIF): la segunda copia ya no paga IA
        otro = dict(D, receptor_nif="B30115901")
        from reportlab.pdfgen import canvas
        buf = io.BytesIO(); cv = canvas.Canvas(buf); cv.drawString(40, 800, "Condiciones generales"); cv.save()
        datos = buf.getvalue()
        with mock.patch.object(prefiltro, "revisar", return_value=None):
            r1, n1 = self._proc(c, "gmail_11111111_cond.pdf", datos, d=otro, text="")
            r2, n2 = self._proc(c, "gmail_22222222_cond.pdf", datos, d=otro, text="")
        self.assertEqual((r1, n1), ("no es tuya", 1))
        self.assertEqual((r2, n2), ("descartada", 0))
        self.assertEqual(self.filas(c)[-1][5:], ("ya_descartada", "prefiltro"))

    def test_restaurar_se_salta_los_filtros(self):
        c = _db()
        with tempfile.TemporaryDirectory() as d:
            logo = _png(Path(d) / "l.png", 200, 60).read_bytes()
        r, n = self._proc(c, "upload_x_logo.png", logo, forzar=True)
        self.assertEqual(n, 1)
        self.assertNotEqual(r, "descartada")

    def test_resumen(self):
        c = _db()
        self._proc(c, "gmail_ab12cd34_f.png", os.urandom(64))
        with tempfile.TemporaryDirectory() as d:
            self._proc(c, "tg_1_logo.png", _png(Path(d) / "l.png", 200, 60).read_bytes())
        mes = c.execute("SELECT mes FROM ia_documentos LIMIT 1").fetchone()[0]
        s = ia_documentos.resumen(c, mes)
        self.assertEqual((s["total"]["documentos"], s["total"]["llamadas"], s["total"]["sin_ia"]), (2, 1, 1))
        self.assertEqual({x["clave"] for x in s["por_resultado"]}, {"factura", "no_detectada"})
        self.assertEqual({x["clave"] for x in s["por_fuente"]}, {"gmail", "telegram"})
        self.assertEqual(ia_documentos.resumen(c, mes, 99)["total"]["documentos"], 0)


import test_api as TA


class Admin(TA.Base):
    def test_solo_admin(self):
        self.alta("ana@gmail.com")
        self.assertEqual(self.c.get("/v1/admin/ia-coste").status_code, 403)
        with mock.patch.dict(os.environ, {"ADMIN_EMAILS": "otro@x.com, ANA@gmail.com"}):
            r = self.c.get("/v1/admin/ia-coste?mes=2026-10&cliente=1")
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["total"]["documentos"], 0)
            self.assertEqual(self.c.get("/v1/admin/ia-coste?mes=2026-13").status_code, 400)


if __name__ == "__main__":
    unittest.main()
