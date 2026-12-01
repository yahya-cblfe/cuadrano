"""cuadrano-sync sin quedarse sin memoria: filtro de PDF acotado, archivos enormes ni se descargan, la caché se libera
tras subir, y cada ejecución se para limpia (tope de documentos o memoria alta) para seguir en la siguiente."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, time, tracemalloc, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from core import pipeline as P, storage
from core.db import connect, init_db
from integrations import google_sync as G


def pdf(path, pages, lines):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    for i in range(pages):
        for j, l in enumerate(lines(i)): c.drawString(40, 800 - j * 13, l)
        c.showPage()
    c.save(); return Path(path)


class Filtro(unittest.TestCase):
    def setUp(self): self.d = Path(tempfile.mkdtemp())

    def test_long_pdf_is_rejected_cheaply(self):
        p = pdf(self.d / "manual.pdf", 120, lambda i: [f"p{i} total base iva fecha 12/03/2026 12345678Z" for _ in range(40)])
        tracemalloc.start(); t0 = time.time()
        self.assertFalse(G.terminada(p, "12345678Z"))
        _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
        self.assertLess(peak, 50e6); self.assertLess(time.time() - t0, 10)      # it used to read every page: ~3 GB for 300 pages

    def test_invoice_still_detected(self):
        p = pdf(self.d / "f.pdf", 1, lambda i: ["FACTURA F-1", "Fecha: 12/03/2026", "NIF cliente 12345678Z", "Base 100,00", "IVA 21,00", "TOTAL 121,00"])
        self.assertTrue(G.terminada(p, "12345678Z"))


class Descargas(unittest.TestCase):
    """Drive: size from the listing; too big -> never downloaded, remembered. Uploaded -> cache copy freed."""
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(storage, "existe", return_value=False), mock.patch.object(storage, "descartado", return_value=False),
                        mock.patch.object(storage, "marcar_descartado"), mock.patch.object(storage, "subir"), mock.patch.object(storage, "soltar"),
                        mock.patch.object(G, "carpeta", return_value=self.tmp), mock.patch.object(G, "terminada", return_value=True),
                        mock.patch.object(G, "recordar_drive")]
        self.m = [p.start() for p in self.patches]

    def tearDown(self):
        for p in self.patches: p.stop()

    def test_drive_skips_big_files_and_frees_cache(self):
        files = [{"id": "big", "name": "manual.pdf", "mimeType": "application/pdf", "size": str(G.MAX_BYTES + 1)},
                 {"id": "ok", "name": "factura.pdf", "mimeType": "application/pdf", "size": "2048"}]
        drive = mock.MagicMock(); drive.files.return_value.list.return_value.execute.return_value = {"files": files}
        bajadas = []
        def bajar(req, ruta): bajadas.append(ruta.name); ruta.write_bytes(b"%PDF")
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "bajar", side_effect=bajar):
            self.assertEqual(G.sync_drive(mock.MagicMock(), 7, "12345678Z"), ["factura.pdf"])
        self.assertEqual(bajadas, ["factura.pdf"])                                     # the big one was never downloaded
        storage.marcar_descartado.assert_called_once_with("sync/7/manual.pdf")
        storage.soltar.assert_called_once_with("sync/7/factura.pdf")                   # cache copy freed right after upload


class GuardaDescargas(unittest.TestCase):
    def test_drive_stops_before_downloading_when_memory_is_high(self):
        files = [{"id": str(i), "name": f"f{i}.pdf", "mimeType": "application/pdf", "size": "100"} for i in range(3)]
        drive = mock.MagicMock(); drive.files.return_value.list.return_value.execute.return_value = {"files": files}
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "bajar") as bajar,              mock.patch.object(G, "carpeta", return_value=Path(tempfile.mkdtemp())), mock.patch.object(storage, "memoria_alta", return_value=True):
            self.assertEqual(G.sync_drive(mock.MagicMock(), 7, "12345678Z"), [])
        bajar.assert_not_called()


class Ejecucion(unittest.TestCase):
    """sincronizar() stops cleanly (pendientes=True) at the per-run cap or when memory is high."""
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "s.db"); self.con = init_db(connect(self.db))
        self.cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('T', '12345678Z')").lastrowid; self.con.commit()
        keys = [f"sync/{self.cid}/upload_{i}.pdf" for i in range(5)]
        f = Path(tempfile.mkdtemp()) / "x.pdf"; f.write_bytes(b"%PDF")
        self.patches = [mock.patch.object(config, "sin_sync", return_value=True), mock.patch.object(storage, "listar", return_value=keys),
                        mock.patch.object(storage, "ruta_local", return_value=f), mock.patch.object(storage, "soltar"),
                        mock.patch.object(P, "procesar", return_value="revisar")]
        for p in self.patches: p.start()

    def tearDown(self):
        for p in self.patches: p.stop()
        self.con.close()

    def test_cap_per_run(self):
        with mock.patch.object(P, "MAX_NUEVOS_RUN", 2), mock.patch.object(P, "memoria_alta", return_value=False):
            r = P.sincronizar(self.con, solo=self.cid, log=lambda *a, **k: None)[self.cid]
        self.assertEqual((r["procesados"], r.get("pendientes")), (2, True))

    def test_memory_guard(self):
        with mock.patch.object(P, "memoria_alta", return_value=True), mock.patch.object(P, "memoria_mb", return_value=900.0):
            r = P.sincronizar(self.con, solo=self.cid, log=lambda *a, **k: None)[self.cid]
        self.assertEqual((r["procesados"], r.get("pendientes")), (0, True))

    def test_memory_reading(self):
        m = P.memoria_mb()
        self.assertTrue(m is None or m > 0)                                             # None off Linux, MB on Cloud Run


if __name__ == "__main__":
    unittest.main()
