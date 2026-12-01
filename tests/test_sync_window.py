"""Ventana de facturas (año en curso + anterior), paginación de Gmail/Drive, Gmail incremental y marcas de descartados."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sqlite3, sys, tempfile, unittest
from datetime import date
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from core import pipeline as P, storage
from integrations import google_sync as G


class Window(unittest.TestCase):
    def test_scan_desde_rolls_with_the_year(self):
        for hoy, esperado in ((date(2026, 10, 17), date(2025, 1, 1)), (date(2027, 1, 2), date(2026, 1, 1))):
            with mock.patch("datetime.date", wraps=date) as d:
                d.today.return_value = hoy
                self.assertEqual(config.scan_desde(), esperado)

    def test_gmail_incremental(self):
        c = sqlite3.connect(":memory:"); c.execute("CREATE TABLE clientes (id INTEGER PRIMARY KEY, last_sync_gmail TEXT)")
        c.execute("INSERT INTO clientes VALUES (1, NULL), (2, ?), (3, '2019-05-01T10:00:00+00:00')",
                  (f"{date.today().isoformat()}T08:00:00+00:00",))
        self.assertEqual(P.desde_gmail(c, 1), config.scan_desde())                     # first sync: whole window
        self.assertEqual((date.today() - P.desde_gmail(c, 2)).days, 3)                 # then only new mail (3-day margin)
        self.assertEqual(P.desde_gmail(c, 3), config.scan_desde())                     # never before the window
        P.olvidar_sync_gmail(c, 2); self.assertEqual(P.desde_gmail(c, 2), config.scan_desde())


class Pages(unittest.TestCase):
    def test_follows_next_page_and_caps(self):
        pages = {None: {"messages": [1, 2], "nextPageToken": "a"}, "a": {"messages": [3, 4], "nextPageToken": "b"}, "b": {"messages": [5]}}
        self.assertEqual(G._paginas(lambda t: pages[t], "messages", 100), [1, 2, 3, 4, 5])
        self.assertEqual(G._paginas(lambda t: pages[t], "messages", 3), [1, 2, 3])


class Discarded(unittest.TestCase):
    def test_marker_outside_listing(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.object(config, "DATOS_DIR", type(config.DATOS_DIR)(tmp)), mock.patch.object(storage, "modo", return_value="local"):
            storage.guardar("sync/9/gmail_ab_factura.pdf", b"%PDF")
            self.assertFalse(storage.descartado("sync/9/gmail_ab_factura.pdf"))
            storage.marcar_descartado("sync/9/gmail_ab_factura.pdf"); storage.borrar("sync/9/gmail_ab_factura.pdf")
            self.assertTrue(storage.descartado("sync/9/gmail_ab_factura.pdf"))
            self.assertEqual(storage.listar("sync/9"), [])                               # the marker is never processed


if __name__ == "__main__":
    unittest.main()
