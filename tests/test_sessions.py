"""Sesiones de la cookie: crear, recuperar al recargar, cerrar sesión, caducidad y revocación al restablecer la contraseña."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import hashlib, os, sqlite3, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import auth
from core.db import connect, init_db


class Sessions(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "s.db"); init_db(connect(self.db)).close()
        self.uid = auth.register("ses@test.local", "secreta123", "12345678Z", db=self.db)

    def test_roundtrip_and_logout(self):
        tok = auth.crear_sesion(self.uid, db=self.db)
        u = auth.usuario_por_sesion(tok, db=self.db)
        self.assertEqual((u["id"], u["email"]), (self.uid, "ses@test.local"))
        c = sqlite3.connect(self.db)
        self.assertEqual(c.execute("SELECT token_hash FROM sesiones").fetchone()[0], hashlib.sha256(tok.encode()).hexdigest())  # only the hash is stored
        c.close()
        auth.cerrar_sesion(tok, db=self.db)
        self.assertIsNone(auth.usuario_por_sesion(tok, db=self.db))

    def test_bad_and_expired_tokens(self):
        for bad in (None, "", "x" * 300, "nope"):
            self.assertIsNone(auth.usuario_por_sesion(bad, db=self.db))
        tok = auth.crear_sesion(self.uid, db=self.db)
        c = sqlite3.connect(self.db); c.execute("UPDATE sesiones SET caduca=?", (time.time() - 1,)); c.commit(); c.close()
        self.assertIsNone(auth.usuario_por_sesion(tok, db=self.db))

    def test_password_reset_revokes_all_sessions(self):
        toks = [auth.crear_sesion(self.uid, db=self.db) for _ in range(2)]
        c = sqlite3.connect(self.db)
        c.execute("CREATE TABLE IF NOT EXISTS reset_tokens (token_hash TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL, caduca REAL NOT NULL)")
        c.execute("INSERT INTO reset_tokens VALUES (?,?,?)", (hashlib.sha256(b"rst").hexdigest(), self.uid, time.time() + 600)); c.commit(); c.close()
        self.assertTrue(auth.restablecer("rst", "nuevaclave123", db=self.db))
        self.assertTrue(all(auth.usuario_por_sesion(t, db=self.db) is None for t in toks))


if __name__ == "__main__":
    unittest.main()
