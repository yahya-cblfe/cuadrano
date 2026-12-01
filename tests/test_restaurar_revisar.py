"""Restaurar desde No detectadas: el archivo SIEMPRE queda en Facturas «por revisar» (tipo 'revisar'), nunca se vuelve a
descartar (tampoco por la regla del NIF del titular) ni entra como ingreso/gasto sin que el usuario lo mire; si la lectura
falla o no parece factura, queda igualmente por revisar con los campos vacíos. La entrada de No detectadas solo se quita
cuando la fila de facturas ya existe. En la API va en segundo plano (Procesando…) y se sigue por GET /undetected/{id}.
BD y almacenamiento temporales: nunca facturas.db ni datos/."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from core import no_detectadas as N, storage
from core.db import connect, init_db

NIF = "12345678Z"


def pdf(path: Path, lineas) -> Path:
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path))
    for j, l in enumerate(lineas): c.drawString(60, 780 - 16 * j, l)
    c.save(); return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = str(self.tmp / "r.db"); init_db(connect(self.db)).close()
        self.p = [mock.patch.dict(os.environ, {"FACTURAS_DB": self.db, "STORAGE": "local", "FACTURAS_TESTING": "1"}),
                  mock.patch.object(config, "DATOS_DIR", self.tmp / "datos")]
        for p in self.p: p.start()
        c = connect(self.db)
        c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana Jardines', ?)", (NIF,)); c.commit(); c.close()
        # un PDF de otra empresa (sin el NIF del titular): el escaneo lo descartó por la regla del NIF
        self.otro = pdf(self.tmp / "factura_otro.pdf", ["FACTURA F-77", "Fecha 10/09/2026", "Proveedor SL CIF B12345674",
                                                       "Cliente: Otra SL CIF B89931653", "Base imponible 100,00", "IVA 21% 21,00", "TOTAL 121,00"])
        self.nd = N.registrar_descartado(1, "gmail", "factura_otro.pdf", "NIF distinto al del titular.", "nif_distinto", data=self.otro.read_bytes())

    def tearDown(self):
        for p in reversed(self.p): p.stop()

    def fila(self, rid):
        c = connect(self.db)
        try: return c.execute("SELECT tipo, revisada, motivo, total, numero, archivo FROM facturas WHERE rowid=? AND cliente_id=1", (int(rid),)).fetchone()
        finally: c.close()

    def vivas(self):
        return [x["id"] for x in N.listar(1)]


class Restaurar(Base):
    def test_lectura_buena_queda_por_revisar_aunque_no_lleve_el_nif(self):
        """La IA la lee (y no lleva el NIF del titular): con forzar no se descarta y queda por revisar, no como gasto."""
        ia = {"numero": "F-77", "emisor_nombre": "Proveedor SL", "emisor_nif": "B12345674", "receptor_nombre": "Otra SL",
              "receptor_nif": "B89931653", "fecha": "10/09/2026", "base": "100", "iva": "21", "irpf": "0", "total": "121"}
        with mock.patch("core.llm.extraer", return_value=ia), mock.patch("core.motor.decidir_llm", return_value={"tipo": "gasto", "motivo": "x"}):
            r = N.restaurar(1, self.nd)
        self.assertEqual(r["message_es"], "Restaurada, revísala.")
        tipo, revisada, motivo, total, numero, archivo = self.fila(r["invoiceId"])
        self.assertEqual((tipo, revisada), ("revisar", 0)); self.assertIn("Restaurada", motivo)
        self.assertEqual((total, numero), (121.0, "F-77"))   # los datos leídos se conservan
        self.assertNotIn(str(self.nd), self.vivas())          # quitada de No detectadas
        self.assertFalse(storage.existe(f"sync/1/.nd/{self.nd}"))

    def test_si_la_lectura_falla_queda_por_revisar_con_campos_vacios(self):
        def peta(cid, ruta, src): raise RuntimeError("IA caída")
        r = N.restaurar(1, self.nd, ingerir=peta)
        tipo, revisada, motivo, total, numero, archivo = self.fila(r["invoiceId"])
        self.assertEqual((tipo, revisada, total, numero), ("revisar", 0, 0, ""))
        self.assertIn("completa los datos", motivo); self.assertIn("completa los datos", r["message_es"])
        self.assertTrue(storage.existe(f"sync/1/{archivo}"))   # «Ver original» funciona
        self.assertNotIn(str(self.nd), self.vivas())

    def test_si_no_parece_factura_tambien_queda_por_revisar(self):
        r = N.restaurar(1, self.nd, ingerir=lambda cid, ruta, src: {"estado": "descartado", "factura_id": None, "motivo": "no es tuya"})
        self.assertEqual(self.fila(r["invoiceId"])[0], "revisar")

    def test_mismo_archivo_ya_en_facturas_no_se_duplica(self):
        primero = N.restaurar(1, self.nd, ingerir=lambda cid, ruta, src: {"estado": "error"})["invoiceId"]
        otra = N.registrar_descartado(1, "drive", "copia.pdf", "No parece una factura.", "no_parece_factura", data=self.otro.read_bytes())
        segundo = N.restaurar(1, otra, ingerir=lambda cid, ruta, src: {"estado": "error"})["invoiceId"]
        self.assertEqual(primero, segundo)
        c = connect(self.db)
        self.assertEqual(c.execute("SELECT COUNT(*) FROM facturas WHERE cliente_id=1").fetchone()[0], 1); c.close()

    def test_no_se_quita_de_no_detectadas_si_no_se_pudo_guardar(self):
        with mock.patch("core.pipeline.guardar_para_revisar", side_effect=RuntimeError("BD caída")):
            with self.assertRaises(RuntimeError):
                N.restaurar(1, self.nd, ingerir=lambda cid, ruta, src: {"estado": "error"})
        self.assertIn(str(self.nd), self.vivas())                # sigue ahí, con su copia
        self.assertTrue(storage.existe(f"sync/1/.nd/{self.nd}"))

    def test_en_segundo_plano_responde_al_momento_y_acaba_por_revisar(self):
        lento = lambda cid, ruta, src: (time.sleep(0.4), {"estado": "error"})[1]   # noqa: E731
        t0 = time.time()
        r = N.iniciar_restauracion(1, self.nd, ingerir=lento, en_hilo=True)
        self.assertLess(time.time() - t0, 0.3); self.assertEqual(r["state"], "restoring")
        self.assertEqual(N.listar(1)[0].get("restoreState"), "restoring")   # la fila dice «Procesando…»
        for _ in range(100):
            st = N.estado_restauracion(1, self.nd)
            if st["state"] != "restoring": break
            time.sleep(0.05)
        self.assertEqual(st["state"], "done"); self.assertEqual(st["message_es"], "Restaurada, revísala.")
        self.assertEqual(self.fila(st["invoiceId"])[0], "revisar")

    def test_otra_cuenta_no_puede_restaurar(self):
        with self.assertRaises(N.ErrorBin):
            N.iniciar_restauracion(2, self.nd, en_hilo=False)


class RestaurarLoQueYaEsFactura(Base):
    """2026-10-24: restaurar un duplicado de la sincronización (mismos bytes que una factura ya guardada) pasaba esa
    factura correcta a «revisar» y la app la enseñaba al revés. Ahora no se toca."""
    def test_no_degrada_la_factura_existente(self):
        import hashlib
        h = hashlib.sha256(self.otro.read_bytes()).hexdigest()
        c = connect(self.db)
        c.execute("INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, emisor_nif, receptor_nif, total, cuadra, revisada, confianza, file_hash) "
                  "VALUES (?,1,'f.pdf','drive','ingreso',?,'B89931653',121,1,0,1.0,?)", (h, NIF, h)); c.commit(); c.close()
        with mock.patch("core.llm.extraer", side_effect=ValueError("no debería leerse bien")):
            r = N.restaurar(1, self.nd)
        c = connect(self.db)
        try: self.assertEqual(c.execute("SELECT tipo, revisada FROM facturas WHERE rowid=?", (int(r["invoiceId"]),)).fetchone(), ("ingreso", 0))
        finally: c.close()


class RestaurarDesdeLaApp(unittest.TestCase):
    """Como en producción (2026-10-23): un PDF de Gmail ya con prefijo en el nombre. Con la IA saturada no se crea una fila
    vacía (queda en No detectadas, «vuelve a intentarlo»); si la lectura falla, la fila por revisar se ve (documento 200)
    y el nombre no lleva el prefijo dos veces."""
    NOMBRE = "gmail_1990676d_Factura 31 (Electrotec 16 A).xlsx - 1.pdf"

    def setUp(self):
        from tests.test_api import Base as ApiBase
        self.api = ApiBase("setUp"); self.api.setUp(); self.addCleanup(self.api.tearDown)
        e = mock.patch.dict(os.environ, {"FACTURAS_TESTING": "1"}); e.start(); self.addCleanup(e.stop)
        u = self.api.alta(); self.cid = u["cliente_id"]
        self.api.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": __import__("tests.test_api", fromlist=["PW"]).PW})
        f = pdf(self.api.tmp / "f.pdf", ["FACTURA 31", "Emisor Otro SL CIF B12345674", "Cliente Otra SL CIF B89931653", "TOTAL 222,59"])
        self.nd = N.registrar_descartado(self.cid, "gmail", self.NOMBRE, "NIF distinto al del titular.", "nif_distinto", data=f.read_bytes())

    def test_ia_saturada_no_deja_fila_vacia(self):
        from core import llm
        with mock.patch("core.llm.extraer", side_effect=llm.IASaturada("429")):
            r = self.api.c.post(f"/v1/undetected/{self.nd}/restore")
        self.assertEqual(r.json().get("state"), "failed", r.text); self.assertIn("saturada", r.json().get("message_es", ""))
        self.assertEqual(self.api.sql("SELECT count(*) FROM facturas WHERE cliente_id=?", (self.cid,))[0][0], 0)
        self.assertIn(str(self.nd), [str(x["id"]) for x in N.listar(self.cid)])

    def test_lectura_fallida_se_ve_el_documento(self):
        with mock.patch("core.llm.extraer", side_effect=ValueError("json roto")):
            r = self.api.c.post(f"/v1/undetected/{self.nd}/restore")
        fid = r.json().get("invoiceId"); self.assertTrue(fid, r.text)
        arch = self.api.sql("SELECT archivo FROM facturas WHERE rowid=?", (int(fid),))[0][0]
        self.assertEqual(arch.count("gmail_"), 1, arch); self.assertIn("Factura 31 (Electrotec 16 A)", arch)
        d = self.api.c.get(f"/v1/invoices/{fid}"); self.assertEqual(d.status_code, 200, d.text)
        f = self.api.c.get(f"/v1/invoices/{fid}/file"); self.assertEqual(f.status_code, 200, f.text[:200])
        self.assertTrue(f.content.startswith(b"%PDF")); self.assertEqual(f.headers["content-type"], "application/pdf")


if __name__ == "__main__":
    unittest.main()
