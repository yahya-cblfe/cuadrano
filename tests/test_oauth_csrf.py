"""OAuth CSRF: cada state queda atado al navegador que lo pidió (cookie cq_oauth, core.oauth_nav) y conectar Gmail/Drive o
Microsoft exige la sesión iniciada del mismo cliente. Un enlace de vuelta preparado por otro no vale."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, time, unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from core import oauth_nav
from core.db import connect, init_db
import core.google_oauth as G
import test_google_login as TGL
import test_ms_mail as TMS


class Nav(unittest.TestCase):
    def setUp(self):
        self.con = init_db(connect(os.path.join(tempfile.mkdtemp(), "n.db")))

    def tearDown(self):
        self.con.close()

    def test_same_browser_once(self):
        oauth_nav.vincular(self.con, "s1", "navegador-A-0123456789")
        self.assertTrue(oauth_nav.comprobar(self.con, "s1", "navegador-A-0123456789"))
        self.assertFalse(oauth_nav.comprobar(self.con, "s1", "navegador-A-0123456789"))   # un solo uso

    def test_other_or_missing_browser(self):
        oauth_nav.vincular(self.con, "s2", "navegador-A-0123456789")
        self.assertFalse(oauth_nav.comprobar(self.con, "s2", "navegador-B-0123456789"))
        oauth_nav.vincular(self.con, "s3", "navegador-A-0123456789")
        self.assertFalse(oauth_nav.comprobar(self.con, "s3", None))
        oauth_nav.vincular(self.con, "s4", None)   # URL creada sin navegador: la vuelta nunca vale
        self.assertFalse(oauth_nav.comprobar(self.con, "s4", "cualquiera-0123456789"))

    def test_expired(self):
        oauth_nav.vincular(self.con, "s5", "navegador-A-0123456789")
        with mock.patch.object(oauth_nav.time, "time", return_value=time.time() + oauth_nav.TTL + 5):
            self.assertFalse(oauth_nav.comprobar(self.con, "s5", "navegador-A-0123456789"))


class GoogleLogin(TGL.Base):
    def _vuelta(self, nav):
        q = {k: v[0] for k, v in parse_qs(urlsplit(TGL.GL.url("es", navegador=TGL.NAV)).query).items()}
        self.claims = {"iss": "https://accounts.google.com", "aud": TGL.CID_APP, "exp": time.time() + 3600, "nonce": q["nonce"],
                       "sub": "1001", "email": "ana@gmail.com", "email_verified": True}
        return TGL.GL.completar({"code": "4/codigo", "state": q["state"]}, db=self.path, navegador=nav)

    def test_attacker_callback_link_in_victim_browser_is_refused(self):
        r = self._vuelta("navegador-de-la-victima-000")
        self.assertIn("error", r); self.assertNotIn("user", r); self.assertNotIn("nuevo", r)
        self.assertEqual(self.posts, [])   # ni siquiera se canjea el código

    def test_callback_without_cookie_is_refused(self):
        self.assertIn("error", self._vuelta(None))

    def test_same_browser_works(self):
        self.assertIn("nuevo", self._vuelta(TGL.NAV))


class GmailConnect(unittest.TestCase):
    def setUp(self):
        self.con = init_db(connect(os.path.join(tempfile.mkdtemp(), "g.db")))
        G._states(self.con)
        self.con.execute("INSERT INTO oauth_states (state, cliente_id, verifier, creado) VALUES ('st', 7, 'v', ?)", (time.time(),))
        self.con.commit()
        oauth_nav.vincular(self.con, "st", "navegador-A-0123456789")
        self.p = [mock.patch.dict(os.environ, {"GOOGLE_SYNC_ENABLED": "on"}), mock.patch.object(G, "puede_conectar", return_value=True),
                  mock.patch.object(G, "_flow", side_effect=AssertionError("no debe canjear el código"))]
        for p in self.p: p.start()

    def tearDown(self):
        for p in reversed(self.p): p.stop()
        self.con.close()

    def test_not_logged_in_is_refused(self):
        with self.assertRaises(PermissionError): G.callback(self.con, "code", "st", None, "navegador-A-0123456789")

    def test_other_browser_is_refused(self):
        with self.assertRaises(ValueError): G.callback(self.con, "code", "st", 7, "navegador-B-0123456789")

    def test_other_client_is_refused(self):
        with self.assertRaises(ValueError): G.callback(self.con, "code", "st", 8, "navegador-A-0123456789")


class Microsoft(TMS.Base):
    def test_not_logged_in_or_other_browser_is_refused(self):
        for cid, nav in ((None, TMS.NAV), (self.cid, "otro-navegador-0123456789")):
            url = TMS.MO.url_autorizacion(self.cid, navegador=TMS.NAV)
            ok, _ = TMS.MO.completar({"code": "C", "state": parse_qs(urlsplit(url).query)["state"][0]}, cid, nav)
            self.assertFalse(ok)
        self.assertIsNone(self.con.execute("SELECT 1 FROM imap_cuentas WHERE cliente_id=?", (self.cid,)).fetchone())


if __name__ == "__main__":
    unittest.main()
