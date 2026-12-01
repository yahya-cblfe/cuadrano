import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root, for config/core
os.environ["DATABASE_URL"] = ""
_tmp = tempfile.mkdtemp(); os.environ["FACTURAS_DB"] = os.path.join(_tmp, "t.db")
import config
config.database_url = lambda: None   # nunca Postgres en tests aunque .env lo defina
from core import db as cdb, auth, modelos


class TestTipo(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        c = cdb.init_db(cdb.connect(self.db)); c.close()

    def _cid(self, uid):
        c = cdb.connect(self.db)
        try: return c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        finally: c.close()

    def test_tipos(self):
        a = self._cid(auth.register("a@x.es", "secreto123", "12345678Z", db=self.db))
        s = self._cid(auth.register("s@x.es", "secreto123", "B12345674", db=self.db, tipo="sociedad"))
        self.assertEqual(modelos.tipo_cliente(a, self.db), "autonomo")
        self.assertEqual(modelos.tipo_cliente(s, self.db), "sociedad")
        self.assertTrue(modelos.aplica_130(a, self.db))
        self.assertFalse(modelos.aplica_130(s, self.db))
        with self.assertRaises(ValueError):
            auth.register("z@x.es", "secreto123", "X1234567L", db=self.db, tipo="empresa")


if __name__ == "__main__":
    unittest.main()
