"""GET /v1/usage: además de {usadas, limite, pct}, las facturas válidas por fuente (este mes por fecha de alta, y en total);
no cuentan las descartadas, duplicadas ni las que no son facturas. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from api import facturas as F
from core import auth
from core.db import connect, init_db


class UsoPorFuente(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "u.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path}); self.env.start()
        uid = auth.register("ana@gmail.com", "Tr3s-palabras-largas", "12345678Z", db=self.path)
        self.con = init_db(connect(self.path))
        self.cid = self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]

    def tearDown(self):
        self.con.close(); self.env.stop()

    def fila(self, h, origen, tipo="gasto", alta="ahora"):
        if alta == "ahora": alta = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif alta == "viejo": alta = (datetime.now(timezone.utc) - timedelta(days=70)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.con.execute("INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, total, alta) VALUES (?,?,?,?,?,1,?)",
                         (h, self.cid, h, origen, tipo, alta))
        self.con.commit()

    def test_desglose(self):
        self.fila("a", "upload"); self.fila("b", "drive", "ingreso"); self.fila("c", "gmail", "revisar"); self.fila("d", "telegram")
        self.fila("e", "email"); self.fila("f", "imap")
        self.fila("g", "drive", alta="viejo"); self.fila("h", "upload", alta=None)          # de otro mes / de antes de guardar el alta
        for t in ("descartada", "duplicada", "no_factura", "descartar"): self.fila("x" + t, "drive", t)   # no cuentan
        r = F.uso.__wrapped__(None, {"cliente_id": self.cid}, {})
        self.assertEqual(r["month"], {"total": 6, "manual": 1, "drive": 1, "gmail": 1, "telegram": 1, "email": 2})
        self.assertEqual(r["all"], {"total": 8, "manual": 2, "drive": 2, "gmail": 1, "telegram": 1, "email": 2})
        self.assertEqual(r["limits"], {"mes": r["limite"]}); self.assertIn("plan", r)
        self.assertEqual({"usadas", "limite", "pct"} - set(r), set())   # lo de siempre sigue igual

    def test_alta_se_guarda_al_procesar(self):
        cols = {x[1] for x in self.con.execute("PRAGMA table_info(facturas)")}
        self.assertIn("alta", cols)
        import inspect
        from core import pipeline
        self.assertIn("alta,por_regla)", inspect.getsource(pipeline._procesar))


if __name__ == "__main__":
    unittest.main()
