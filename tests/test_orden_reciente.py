"""Orden de lectura: lo m\u00e1s reciente primero (Drive por modifiedTime desc, Gmail por fecha desc) tambi\u00e9n en la cola de proceso."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""; _os_env.environ.setdefault("SCAN_PARALELO", "1")
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

FILES = [{"id": "1", "name": "vieja.pdf", "mimeType": "application/pdf", "size": "10", "modifiedTime": "2026-01-05T10:00:00.000Z"},
         {"id": "2", "name": "nueva.pdf", "mimeType": "application/pdf", "size": "10", "modifiedTime": "2026-09-30T10:00:00.000Z"},
         {"id": "3", "name": "media.pdf", "mimeType": "application/pdf", "size": "10", "modifiedTime": "2026-05-01T10:00:00.000Z"}]


class Orden(EscaneoBase):
    def test_drive_pide_modified_time_desc_y_devuelve_lo_nuevo_primero(self):
        from integrations import google_sync as G
        pedidos = []
        drive = mock.MagicMock()
        def listar(**kw): pedidos.append(kw); return SimpleNamespace(execute=lambda: {"files": list(FILES)})   # Drive "desordenado"
        drive.files.return_value.list.side_effect = listar
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")):
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674")
        self.assertEqual(pedidos[0]["orderBy"], "modifiedTime desc"); self.assertIn("modifiedTime", pedidos[0]["fields"])
        self.assertEqual(nuevos, ["nueva.pdf", "media.pdf", "vieja.pdf"])

    def test_cola_recientes_primero_y_luego_el_resto(self):
        from core.pipeline import ordenar_cola
        pend = ["sync/1/a_atrasada.pdf", "sync/1/m_atrasada.pdf", "sync/1/nueva.pdf", "sync/1/vieja.pdf"]
        self.assertEqual(ordenar_cola(pend, ["nueva.pdf", "vieja.pdf", "no_esta.pdf"]),
                         ["sync/1/nueva.pdf", "sync/1/vieja.pdf", "sync/1/a_atrasada.pdf", "sync/1/m_atrasada.pdf"])
        self.assertEqual(ordenar_cola(pend, []), pend)   # sin descargas nuevas, el orden de siempre

    def test_sincronizar_procesa_en_ese_orden_con_progreso(self):
        import core.pipeline as P
        from core import storage
        for n in ("a_atrasada.pdf", "nueva.pdf", "vieja.pdf", "media.pdf"): storage.guardar(f"sync/{self.cid}/{n}", b"%PDF")
        visto, prog = [], []
        con = P.db()
        with mock.patch.object(P, "procesar", side_effect=lambda ruta, *a, **k: visto.append(ruta.name) or "ingreso"), \
             mock.patch.object(P, "memoria_alta", return_value=False), mock.patch.object(P.config, "sin_sync", return_value=False), \
             mock.patch("core.google_oauth.toca_escanear", return_value=True), \
             mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])), \
             mock.patch.object(P, "sync_drive", return_value=["nueva.pdf", "media.pdf", "vieja.pdf"]), \
             mock.patch.object(P, "sync_gmail", return_value=[]):
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, progreso=lambda h, t: prog.append((h, t)))
        con.close()
        self.assertEqual(visto, ["nueva.pdf", "media.pdf", "vieja.pdf", "a_atrasada.pdf"])
        self.assertEqual(prog[0], (0, 4)); self.assertEqual(prog[-1], (4, 4))


if __name__ == "__main__":
    unittest.main()
