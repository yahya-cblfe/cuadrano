"""La misma factura llegada por dos vías (adjunto de Gmail y copia en Drive, ficheros distintos) cuenta una sola vez."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sqlite3, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import pipeline as P
from core.db import init_db

FILA = "INSERT INTO facturas (hash,cliente_id,archivo,origen,tipo,fecha,emisor_nif,receptor_nif,base,iva,total,cuadra,revisada,numero) VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?)"


def _db():
    c = sqlite3.connect(":memory:"); init_db(c); return c


class YaRegistrada(unittest.TestCase):
    def test_mismo_emisor_numero_total_otra_via(self):
        c = _db()
        c.execute(FILA, ("h1", 1, "gmail_x_Factura 35.pdf", "gmail", "ingreso", "2026-09-30", "08960243H", "B92820836", 2122.5, 445.73, 2568.23, 0, "35"))
        self.assertTrue(P.ya_registrada(c, 1, "08960243H", "B92820836", " 35 ", "2026-09-30", 2568.23))   # copia en Drive
        self.assertFalse(P.ya_registrada(c, 1, "08960243H", "B92820836", "36", "2026-09-30", 2568.23))    # otra factura
        self.assertFalse(P.ya_registrada(c, 1, "08960243H", "B92820836", "35", "2026-09-30", 100.0))      # mismo nº, otro importe
        self.assertFalse(P.ya_registrada(c, 2, "08960243H", "B92820836", "35", "2026-09-30", 2568.23))    # otra cuenta

    def test_sin_numero_usa_fecha(self):
        c = _db()
        c.execute(FILA, ("h1", 1, "t.jpg", "telegram", "revisar", "2026-06-15", "A73577256", "", 60, 12.6, 72.6, 0, ""))
        self.assertTrue(P.ya_registrada(c, 1, "A73577256", "", "", "2026-06-15", 72.6))
        self.assertFalse(P.ya_registrada(c, 1, "A73577256", "", "", "2026-06-16", 72.6))


class MarcarDuplicados(unittest.TestCase):
    def test_deja_una_y_prefiere_la_revisada(self):
        c = _db()
        c.execute(FILA, ("a", 1, "gmail_a.pdf", "gmail", "ingreso", "2026-09-30", "08960243H", "B92820836", 10, 2.1, 12.1, 0, "35"))
        c.execute(FILA, ("b", 1, "Factura 35.pdf", "drive", "ingreso", "2026-09-30", "08960243H", "B92820836", 10, 2.1, 12.1, 1, "35"))
        c.execute(FILA, ("c", 1, "Factura 36.pdf", "drive", "ingreso", "2026-09-30", "08960243H", "B92820836", 10, 2.1, 12.1, 0, "36"))
        self.assertEqual(P.marcar_duplicados(c, 1), 1)
        tipos = dict(c.execute("SELECT archivo, tipo FROM facturas").fetchall())
        self.assertEqual(tipos, {"gmail_a.pdf": "duplicada", "Factura 35.pdf": "ingreso", "Factura 36.pdf": "ingreso"})
        self.assertEqual(P.marcar_duplicados(c, 1), 0)   # idempotente


class Releer(unittest.TestCase):
    """Re-reading a saved invoice: replaced only when the new reading saves a row; otherwise the old one stays as it was."""
    def _con(self, tmpdir):
        from pathlib import Path
        c = _db()
        c.execute(FILA, ("h1", 1, "jazz.pdf", "gmail", "gasto", "2026-09-26", "A82009812", "08960243H", 46.75, -33.75, 13.0, 0, "S11/1"))
        f = Path(tmpdir) / "jazz.pdf"; f.write_bytes(b"%PDF-1.4 test")
        return c, f

    def _run(self, resultado):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            c, f = self._con(d)
            rid = c.execute("SELECT rowid FROM facturas").fetchone()[0]
            def fake(ruta, con, cid, origen=None, contar=True, anotar=True):
                if isinstance(resultado, Exception): raise resultado
                if resultado == "gasto":   # the new reading saves the corrected invoice
                    con.execute(FILA, ("h1", cid, ruta.name, origen, "gasto", "2026-09-26", "A82009812", "08960243H", 46.75, 9.82, 56.57, 0, "S11/1"))
                return resultado
            with mock.patch.object(P.storage, "existe", return_value=True), mock.patch.object(P.storage, "ruta_local", return_value=f), \
                 mock.patch.object(P, "procesar", side_effect=fake):
                try: r = P.releer(c, 1, rid)
                except RuntimeError: r = "error"
            return r, c.execute("SELECT cliente_id, total FROM facturas ORDER BY rowid").fetchall()

    def test_reemplaza(self):
        self.assertEqual(self._run("gasto"), ("gasto", [(1, 56.57)]))
    def test_descartada_deja_la_antigua(self):
        self.assertEqual(self._run("descartada"), ("descartada", [(1, 13.0)]))
    def test_error_deja_la_antigua(self):
        self.assertEqual(self._run(RuntimeError("IA caída")), ("error", [(1, 13.0)]))

if __name__ == "__main__": unittest.main()
