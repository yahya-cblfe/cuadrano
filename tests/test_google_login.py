"""«Iniciar sesión con Google» contra un Google de mentira (endpoint de tokens simulado), con BD temporal: solo openid,
email y profile (nunca Gmail ni Drive), PKCE + nonce + state de un solo uso, id_token comprobado (iss, aud, exp, nonce,
email_verified), enlace por correo solo si Google es la autoridad, alta sin contraseña con NIF/CIF y condiciones, 2FA
respetado, y las cuentas sin contraseña pueden crearla, quitar el 2FA y borrarse."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import base64, hashlib, json, os, sys, tempfile, time, unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
import core.google_login as GL
import core.pipeline as P
from core import auth
from core.db import connect, init_db

CID_APP, SECRETO = "123-abc.apps.googleusercontent.com", "GOCSPX-secreto-de-prueba"
NAV = "navegador-de-prueba-0123456789"
CLIENTE = json.dumps({"web": {"client_id": CID_APP, "client_secret": SECRETO}})


def jwt(**c):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{b({'alg': 'RS256'})}.{b(c)}.firma"


class Base(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "g.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path, "GOOGLE_OAUTH_CLIENT_JSON": CLIENTE,
                                                "OAUTH_REDIRECT_URI": "https://app.cuadrano.com/", "GOOGLE_LOGIN_ENABLED": "on"})
        self.env.start()
        self.claims, self.posts = {}, []
        def post(url, data=None, timeout=None, **k):
            self.posts.append((url, dict(data)))
            return mock.Mock(status_code=200, json=lambda: {"access_token": "ya29.token", "id_token": jwt(**self.claims)})
        self.p = mock.patch.object(requests, "post", side_effect=post); self.p.start()

    def tearDown(self):
        self.p.stop(); self.env.stop()

    def vuelta(self, plan=None, **claims):
        """Pide la URL, simula que Google vuelve con un código y devuelve (resultado, parámetros de la URL)."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(GL.url("es", plan=plan, navegador=NAV)).query).items()}
        self.claims = {"iss": "https://accounts.google.com", "aud": CID_APP, "exp": time.time() + 3600, "nonce": q["nonce"],
                       "sub": "1001", "email": "ana@gmail.com", "email_verified": True, "name": "Ana García", **claims}
        return GL.completar({"code": "4/codigo", "state": q["state"]}, db=self.path, navegador=NAV), q

    def con_password(self, email="ana@gmail.com"):
        return auth.register(email, "contraseña123", "12345678Z", db=self.path)


class Oauth(Base):
    def test_only_sign_in_scopes_and_pkce(self):
        u = GL.url("en", navegador=NAV); q = {k: v[0] for k, v in parse_qs(urlsplit(u).query).items()}
        self.assertTrue(u.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
        self.assertEqual(q["scope"].split(), ["openid", "email", "profile"])
        self.assertNotRegex(u, r"gmail|drive|googleapis\.com/auth")   # nunca acceso al correo ni a Drive
        self.assertEqual((q["client_id"], q["redirect_uri"], q["code_challenge_method"], q["hl"]), (CID_APP, "https://app.cuadrano.com/", "S256", "en"))
        self.assertNotIn(SECRETO, u); self.assertTrue(q["state"].startswith("gl."))
        c = init_db(connect(self.path))
        v, n, l_ = c.execute("SELECT verifier, nonce, lang FROM google_login_states WHERE state=?", (q["state"],)).fetchone(); c.close()
        self.assertEqual(q["code_challenge"], base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode())
        self.assertEqual((q["nonce"], l_), (n, "en"))

    def test_not_offered_when_off_or_without_client(self):
        self.assertTrue(GL.disponible())
        with mock.patch.dict(os.environ, {"GOOGLE_LOGIN_ENABLED": "off"}): self.assertFalse(GL.disponible())
        with mock.patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT_JSON": ""}): self.assertFalse(GL.disponible())
        with mock.patch.dict(os.environ, {"GOOGLE_SYNC_ENABLED": "off"}): self.assertTrue(GL.disponible())   # Gmail/Drive aparte

    def test_new_account_and_single_use_state(self):
        r, q = self.vuelta()
        self.assertEqual(r["nuevo"], {"email": "ana@gmail.com", "sub": "1001", "nombre": "Ana García"})
        url, body = self.posts[0]
        self.assertEqual(url, "https://oauth2.googleapis.com/token")
        self.assertEqual((body["grant_type"], body["client_secret"], body["code"]), ("authorization_code", SECRETO, "4/codigo"))
        self.assertTrue(body["code_verifier"])
        r2 = GL.completar({"code": "4/codigo", "state": q["state"]}, db=self.path, navegador=NAV)
        self.assertIn("caducado", r2["error"])

    def test_plan_viaja_en_el_state(self):
        r, _ = self.vuelta(plan="pro")
        self.assertEqual(r["plan"], "pro"); self.assertIn("nuevo", r)   # solo el plan elegido: Pro lo da Stripe, no el login
        self.assertIsNone(self.vuelta(plan="premium")[0]["plan"])        # fuera de la lista blanca
        self.assertIsNone(self.vuelta()[0]["plan"])

    def test_bad_id_tokens_are_refused(self):
        for malo in ({"aud": "otra-app"}, {"iss": "https://evil.example"}, {"exp": time.time() - 3600}, {"nonce": "otro"},
                     {"email_verified": False}, {"sub": ""}):
            r, _ = self.vuelta(**malo)
            self.assertIn("error", r, malo); self.assertNotIn("user", r); self.assertNotIn("nuevo", r)

    def test_cancelled(self):
        _, q = self.vuelta()
        r = GL.completar({"error": "access_denied", "state": GL.url("es", navegador=NAV).split("state=")[1].split("&")[0]}, db=self.path)
        self.assertIn("cancelado", r["error"])


class Cuentas(Base):
    def test_gmail_account_links_by_email_then_by_sub(self):
        uid = self.con_password()
        r, _ = self.vuelta()
        self.assertEqual(r["user"]["id"], uid)
        r, _ = self.vuelta(email="ana.nueva@gmail.com")   # mismo sub, otro correo: la misma cuenta
        self.assertEqual(r["user"]["id"], uid)

    def test_non_google_email_needs_the_password(self):
        self.con_password("ana@miempresa.es")
        r, _ = self.vuelta(email="ana@miempresa.es")
        self.assertIn("entra con tu contraseña", r["error"])
        r, _ = self.vuelta(email="ana@miempresa.es", hd="miempresa.es")   # Google Workspace: Google sí es la autoridad
        self.assertIn("user", r)

    def test_account_linked_to_another_google_account(self):
        self.con_password()
        self.vuelta()                    # enlaza el sub 1001
        r, _ = self.vuelta(sub="2002")   # otra cuenta de Google con el mismo correo
        self.assertIn("otra cuenta de Google", r["error"])

    def test_google_only_account(self):
        uid = auth.register_google("bea@gmail.com", "3003", "87654321X", db=self.path, nombre="Bea")
        self.assertFalse(auth.tiene_password(uid, db=self.path))
        self.assertIsNone(auth.login("bea@gmail.com", "", db=self.path))             # sin contraseña no se entra con contraseña
        self.assertIsNone(auth.login("bea@gmail.com", "cualquiera1", db=self.path))
        self.assertTrue(auth.email_verificado(uid, db=self.path))
        self.assertEqual(auth.usuario_google("3003", "bea@gmail.com", True, db=self.path)["id"], uid)
        self.assertIsNone(auth.cambiar_password(uid, "", "nuevaClave2026", db=self.path))   # crear contraseña: sin «actual»
        self.assertTrue(auth.tiene_password(uid, db=self.path))
        self.assertIsNotNone(auth.login("bea@gmail.com", "nuevaClave2026", db=self.path))
        self.assertIsNotNone(auth.cambiar_password(uid, "", "otraClave2027", db=self.path))  # ya tiene: ahora sí la pide

    def test_signup_rules_still_apply(self):
        with self.assertRaises(ValueError): auth.register_google("x@mailinator.com", "1", "12345678Z", db=self.path)
        with self.assertRaises(ValueError): auth.register_google("x@gmail.com", "1", "12345678A", db=self.path)   # NIF mal
        auth.register_google("x@gmail.com", "1", "12345678Z", db=self.path)
        with self.assertRaises(ValueError): auth.register_google("y@gmail.com", "2", "12345678Z", db=self.path)   # NIF repetido

    def test_delete_google_only_account_without_password(self):
        uid = auth.register_google("bea@gmail.com", "3003", "87654321X", db=self.path)
        self.assertIsNone(auth.eliminar_cuenta(uid, "", db=self.path))
        self.assertIsNone(auth.usuario_google("3003", "bea@gmail.com", True, db=self.path))
        uid2 = self.con_password()
        self.assertEqual(auth.eliminar_cuenta(uid2, "", db=self.path), "La contraseña no es correcta.")   # con contraseña, la pide



if __name__ == "__main__":
    unittest.main()
