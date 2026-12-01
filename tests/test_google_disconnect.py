"""Desconectar Google: revoca el token en Google (cuerpo, no URL) y lo borra de la BD, aunque Google no responda."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sqlite3, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.google_oauth as G
import core.pipeline as P


class Disconnect(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "g.db")
        c = sqlite3.connect(self.path)
        c.execute("CREATE TABLE google_tokens (cliente_id INTEGER PRIMARY KEY, token_enc TEXT, updated_at TEXT, email TEXT)")
        c.execute("INSERT INTO google_tokens VALUES (7, 'enc', 'x', 'ana@gmail.com')")
        c.execute("CREATE TABLE clientes (id INTEGER PRIMARY KEY, last_sync_gmail TEXT)")
        c.execute("INSERT INTO clientes VALUES (7, '2026-10-01T06:00:00+00:00')"); c.commit(); c.close()
        self.db = mock.patch.object(P, "db", lambda: sqlite3.connect(self.path)); self.db.start()
        self.dec = mock.patch.object(G, "descifrar", return_value='{"token": "a", "refresh_token": "r"}'); self.dec.start()

    def tearDown(self):
        self.db.stop(); self.dec.stop()

    def _rows(self):
        c = sqlite3.connect(self.path); n = c.execute("SELECT COUNT(*) FROM google_tokens").fetchone()[0]; c.close(); return n

    def test_revokes_and_deletes(self):
        self.assertTrue(G.conectado(7))
        with mock.patch("requests.post") as post:
            self.assertTrue(G.desconectar(7))
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["data"], {"token": "r"})          # refresh token, in the body
        self.assertNotIn("?", post.call_args.args[0])
        self.assertEqual(self._rows(), 0); self.assertFalse(G.conectado(7))
        c = sqlite3.connect(self.path); self.assertIsNone(c.execute("SELECT last_sync_gmail FROM clientes").fetchone()[0]); c.close()   # next account: full window
        self.assertFalse(G.desconectar(7))                                         # nothing left

    def test_deletes_even_if_google_fails(self):
        with mock.patch("requests.post", side_effect=OSError("down")):
            self.assertTrue(G.desconectar(7))
        self.assertEqual(self._rows(), 0)


if __name__ == "__main__":
    unittest.main()
