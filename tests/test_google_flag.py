"""Gmail/Drive tras GOOGLE_SYNC_ENABLED: apagado, ninguna petición OAuth lleva scopes de Gmail/Drive (ni se construye
ningún flujo) y el escaneo se salta Google; encendido, solo las primeras GOOGLE_SYNC_LIMIT cuentas pueden conectar."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import importlib.util, os, re, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import config
import core.google_oauth as G
import core.pipeline as P
from core.db import add_col, connect, init_db
from integrations import google_sync as GS

SCOPE = re.compile(r"googleapis\.com/auth/(gmail|drive)")
OFF = {"GOOGLE_SYNC_ENABLED": "off", "GOOGLE_SCAN": "on", "GOOGLE_AUTH_MODE": "web"}


class Flujos:
    """Registra cada flujo OAuth de Google que se construya (web y de escritorio) con sus argumentos."""
    def __enter__(self):
        from google_auth_oauthlib import flow
        self.calls = []
        def rec(*a, **k):
            self.calls.append(repr((a, k)))
            m = mock.MagicMock(); m.authorization_url.return_value = ("https://accounts.google.com/o/oauth2/auth?x=1", "s")
            return m
        self.ps = [mock.patch.object(flow.Flow, "from_client_config", side_effect=rec),
                   mock.patch.object(flow.InstalledAppFlow, "from_client_secrets_file", side_effect=rec)]
        for p in self.ps: p.start()
        return self

    def __exit__(self, *e):
        for p in self.ps: p.stop()

    def scopes(self): return [c for c in self.calls if SCOPE.search(c)]


def base(path):
    con = init_db(connect(path))
    con.execute("CREATE TABLE IF NOT EXISTS usuarios (id INTEGER PRIMARY KEY, email TEXT, cliente_id INTEGER, created_at TEXT)")
    return con


class Off(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, OFF); self.env.start()
        self.path = os.path.join(tempfile.mkdtemp(), "g.db"); self.con = base(self.path)
        self.cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Ana', '12345678Z')").lastrowid
        self.con.execute("INSERT INTO usuarios (email, cliente_id) VALUES ('ana@example.com', ?)", (self.cid,)); self.con.commit()
        self.db = mock.patch.object(P, "db", lambda: connect(self.path)); self.db.start()

    def tearDown(self):
        self.db.stop(); self.env.stop(); self.con.close()

    def test_config_has_no_google_scopes(self):
        self.assertFalse(config.google_sync_enabled())
        self.assertEqual(config.google_scopes(), [])
        self.assertFalse(config.escaneo_google())   # GOOGLE_SCAN=on no basta

    def test_web_oauth_never_builds_a_flow(self):
        self.con.execute("CREATE TABLE IF NOT EXISTS oauth_states (state TEXT PRIMARY KEY, cliente_id INTEGER NOT NULL, verifier TEXT NOT NULL, creado REAL NOT NULL)")
        self.con.execute("INSERT INTO oauth_states VALUES ('st', ?, 'v', ?)", (self.cid, time.time())); self.con.commit()
        with Flujos() as f:
            with self.assertRaises(RuntimeError): G.url_autorizacion(self.cid, self.con)
            with self.assertRaises(RuntimeError): G._flow()
            with self.assertRaises(RuntimeError): G.callback(self.con, "code", "st", self.cid)
            self.assertFalse(G.disponible(self.cid))
        self.assertEqual(f.calls, []); self.assertEqual(f.scopes(), [])

    def test_desktop_and_web_login_refused(self):
        tok = os.path.join(tempfile.mkdtemp(), "token_x.json")
        with Flujos() as f:
            for modo in ("desktop", "web"):
                with mock.patch.dict(os.environ, {"GOOGLE_AUTH_MODE": modo}), self.assertRaises(RuntimeError):
                    GS.login(tok, cid=self.cid, con=self.con)
        self.assertEqual(f.calls, []); self.assertFalse(os.path.exists(tok))

    def test_dev_mailbox_tool_refused(self):
        spec = importlib.util.spec_from_file_location("cargar_test_mod", ROOT / "cargar_test.py")
        mod = importlib.util.module_from_spec(spec)
        with mock.patch("dotenv.load_dotenv"): spec.loader.exec_module(mod)   # sin leer el .env real
        with Flujos() as f, self.assertRaises(SystemExit):
            mod.login()
        self.assertEqual(f.calls, [])

    def test_sync_job_skips_google(self):
        with mock.patch.object(P, "login") as login, mock.patch.object(P, "sync_gmail") as gm, mock.patch.object(P, "sync_drive") as dr, \
                mock.patch.object(P.storage, "listar", return_value=[]):   # nada pendiente (los pendientes sí se leen)
            self.assertEqual(P.sincronizar(self.con, log=lambda *a, **k: None), {})
            self.assertEqual(P.sincronizar_ahora(self.cid)["estado"], "pausado")
        login.assert_not_called(); gm.assert_not_called(); dr.assert_not_called()

    def test_every_oauth_call_site_is_gated(self):
        """En todo el código (sin tests ni copias): los scopes de Google solo viven en config.py y en la herramienta de
        pruebas, y cualquier sitio que construya un flujo OAuth o lea el callback pasa por el interruptor."""
        salta = ("tests", ".venv", ".claude", "landing", "node_modules", ".git")
        ficheros = [p for p in ROOT.rglob("*.py") if not any(s in p.relative_to(ROOT).parts for s in salta)
                    and not p.relative_to(ROOT).parts[0].startswith("bak_")]
        con_scopes, flujos = set(), set()
        for p in ficheros:
            s = p.read_text(encoding="utf-8", errors="ignore")
            if SCOPE.search(s): con_scopes.add(p.relative_to(ROOT).as_posix())
            if re.search(r"from_client_config\(|from_client_secrets_file\(|run_local_server\(|google_oauth\.callback\(", s):
                flujos.add(p.relative_to(ROOT).as_posix())
                self.assertRegex(s, r"google_sync_enabled\(\)|google_scopes\(\)", p.name)
        self.assertEqual(con_scopes, {"config.py", "cargar_test.py"})
        self.assertTrue({"core/google_oauth.py", "integrations/google_sync.py", "cargar_test.py", "api/fuentes.py"} <= flujos, flujos)


class Plazas(unittest.TestCase):
    """GOOGLE_SYNC_ENABLED encendido (por defecto): la plaza se ocupa al conectar Google, no por el orden de alta."""
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"GOOGLE_SYNC_LIMIT": "2", "GOOGLE_AUTH_MODE": "web"}); self.env.start()
        os.environ.pop("GOOGLE_SYNC_ENABLED", None)
        self.path = os.path.join(tempfile.mkdtemp(), "g.db"); self.con = base(self.path)
        self.cids = []
        for nombre, nif in (("Demo", P.DEMO_NIF), ("A", "11111111H"), ("B", "22222222J"), ("C", "33333333P")):
            cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES (?, ?)", (nombre, nif)).lastrowid
            self.con.execute("INSERT INTO usuarios (email, cliente_id) VALUES (?, ?)", (f"{nombre.lower()}@example.com", cid))
            add_col(self.con, "usuarios", "plan", "TEXT"); self.con.execute("UPDATE usuarios SET plan='pro' WHERE cliente_id=?", (cid,))   # Gmail/Drive: solo Pro
            self.cids.append(cid)
        self.con.execute("INSERT INTO usuarios (email, cliente_id) VALUES ('a2@example.com', ?)", (self.cids[1],))   # 2º usuario de A
        self.sin_cuenta = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('X', '44444444A')").lastrowid
        self.con.commit()
        self.demo, self.a, self.b, self.c = self.cids
        self.cfg = [mock.patch.object(G, "_client_config", return_value={"web": {}}),
                    mock.patch.object(config, "oauth_redirect_uri", return_value="https://app.cuadrano.com/")]
        for p in self.cfg: p.start()

    def tearDown(self):
        for p in self.cfg: p.stop()
        self.env.stop(); self.con.close()

    def test_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GOOGLE_SYNC_LIMIT", None)
            self.assertTrue(config.google_sync_enabled())
            self.assertEqual(config.google_scopes(), config.GOOGLE_SCOPES)
            self.assertEqual(config.google_sync_limit(), 100)

    def test_first_accounts_only(self):
        self.assertTrue(G.plaza(self.con, self.demo))   # la demo puede y no ocupa
        self.assertTrue(G.plaza(self.con, self.a)); self.assertTrue(G.plaza(self.con, self.b))
        self.assertTrue(G.plaza(self.con, self.c))   # nadie ha conectado: el alta no gasta plaza
        self.assertFalse(G.plaza(self.con, self.sin_cuenta))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM plazas_google").fetchone()[0], 0)

    def test_eligible_account_asks_gmail_and_drive(self):
        with Flujos() as f:
            self.assertTrue(G.url_autorizacion(self.a, self.con).startswith("https://accounts.google.com/"))
        self.assertEqual(len(f.calls), 1)
        for s in config.GOOGLE_SCOPES: self.assertIn(s, f.calls[0])

    def test_account_past_the_limit_cannot_connect(self):
        G.ocupar_plaza(self.con, self.a); G.ocupar_plaza(self.con, self.b)   # límite 2: ya no queda plaza
        with Flujos() as f:
            with self.assertRaises(PermissionError): G.url_autorizacion(self.c, self.con)
            G._states(self.con).execute("INSERT INTO oauth_states VALUES ('st', ?, 'v', ?)", (self.c, time.time())); self.con.commit()
            with self.assertRaises(PermissionError): G.callback(self.con, "code", "st", self.c)
        self.assertEqual(f.calls, [])

    def test_already_connected_account_keeps_access(self):
        self.con.execute("INSERT INTO google_tokens (cliente_id, token_enc, updated_at) VALUES (?, 'enc', 'x')", (self.c,)); self.con.commit()
        self.assertTrue(G.puede_conectar(self.con, self.c))

    def test_local_single_business_without_accounts(self):
        con = init_db(connect(os.path.join(tempfile.mkdtemp(), "solo.db")))
        cid = con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Solo', '55555555K')").lastrowid
        self.assertTrue(G.plaza(con, cid)); con.close()


if __name__ == "__main__":
    unittest.main()
