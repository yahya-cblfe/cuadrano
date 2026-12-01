"""«Conectar con Microsoft» (Outlook/Hotmail por Graph, Mail.Read) contra un Microsoft de mentira (endpoint de tokens y
Graph simulados): solo se piden permisos de lectura, PKCE + state de un solo uso, refresh token cifrado (nunca el access
token), escaneo delta incremental de Recibidos y Enviados, solo GET a Graph, permiso retirado 3 veces -> desconectado,
Graph ocupado o delta caducado sin perder nada, y ningún token ni secreto en los logs."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import base64, contextlib, hashlib, io, json, logging, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from cryptography.fernet import Fernet
import config
import core.imap_sync as I
import core.ms_mail as MM
import core.ms_oauth as MO
import core.pipeline as P
from core import storage
from core.db import connect, init_db

NAV = "navegador-de-prueba-0123456789"
CID_APP, SECRETO = "11111111-2222-3333-4444-555555555555", "secreto-de-la-app-xyz"
G = "https://graph.microsoft.com/v1.0"


def jwt(**claims):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{b({'alg': 'none'})}.{b(claims)}.firma"


class Resp:
    def __init__(self, status=200, cuerpo=None, contenido=b""):
        self.status_code, self._c, self.content = status, cuerpo, contenido
    def json(self):
        if self._c is None: raise ValueError("sin json")
        return self._c
    def raise_for_status(self):
        if self.status_code >= 400: raise requests.HTTPError(str(self.status_code))


def adj(i, nombre, datos=None, tipo="#microsoft.graph.fileAttachment", inline=False):
    return {"@odata.type": tipo, "id": f"A{i}", "name": nombre, "size": len(datos or b"x"), "isInline": inline, "_datos": datos}


class Microsoft:
    """Endpoint de tokens + Graph. Registra cada petición (método, URL, parámetros)."""
    def __init__(self):
        self.peticiones, self.posts, self.token_error, self.scope = [], [], None, "https://graph.microsoft.com/Mail.Read openid email offline_access"
        self.refresh, self.estado_graph = 0, {}
        self.msgs = {
            "m1": [adj(1, "factura_mayo.pdf", b"%PDF factura mayo"), adj(2, "logo.png", b"PNG", inline=True),
                   adj(3, "reenviado", tipo="#microsoft.graph.itemAttachment")],
            "m4": [adj(4, "factura.xml", b"<Facturae/>"), adj(5, "virus.exe", b"MZ")],
            "s1": [adj(6, "emitida_9.pdf", b"%PDF emitida 9")],
            "m5": [adj(7, "factura_junio.pdf", b"%PDF factura junio")],
        }
        self.paginas = {
            "inbox": {"value": [{"id": "m1", "hasAttachments": True}, {"id": "m2", "hasAttachments": False}],
                      "@odata.nextLink": f"{G}/me/mailFolders/inbox/messages/delta?$skiptoken=p2"},
            "inbox-p2": {"value": [{"id": "m3", "@removed": {"reason": "deleted"}}, {"id": "m4", "hasAttachments": True}],
                         "@odata.deltaLink": f"{G}/me/mailFolders/inbox/messages/delta?$deltatoken=d1"},
            "inbox-d1": {"value": [{"id": "m5", "hasAttachments": True}], "@odata.deltaLink": f"{G}/me/mailFolders/inbox/messages/delta?$deltatoken=d2"},
            "inbox-d2": {"value": [], "@odata.deltaLink": f"{G}/me/mailFolders/inbox/messages/delta?$deltatoken=d2"},
            "sentitems": {"value": [{"id": "s1", "hasAttachments": True}], "@odata.deltaLink": f"{G}/me/mailFolders/sentitems/messages/delta?$deltatoken=s1"},
            "sentitems-s1": {"value": [], "@odata.deltaLink": f"{G}/me/mailFolders/sentitems/messages/delta?$deltatoken=s1"},
        }

    def post(self, url, data=None, timeout=None, **k):
        self.posts.append((url, dict(data or {})))
        if self.token_error: return Resp(400, {"error": self.token_error, "error_description": "AADSTS70000 nope"})
        if data.get("grant_type") == "authorization_code":
            return Resp(200, {"access_token": "AT-uno", "refresh_token": "RT-uno", "scope": self.scope,
                              "id_token": jwt(aud=CID_APP, email="Ana@Outlook.es", preferred_username="ana@outlook.es")})
        self.refresh += 1
        return Resp(200, {"access_token": f"AT-{self.refresh + 1}", "refresh_token": f"RT-{self.refresh + 1}"})

    def get(self, sesion, url, params=None, timeout=None, **k):
        self.peticiones.append(("GET", url, dict(params or {}), sesion.headers.get("Authorization")))
        u = urlsplit(url); ruta, q = u.path.replace("/v1.0", ""), parse_qs(u.query)
        if ruta in self.estado_graph: return Resp(self.estado_graph[ruta], {})
        if ruta.endswith("/messages/delta"):
            carpeta = ruta.split("/")[3]
            tok = (q.get("$skiptoken") or q.get("$deltatoken") or [None])[0]
            clave = carpeta if not tok else {"p2": "inbox-p2", "d1": "inbox-d1", "d2": "inbox-d2", "s1": "sentitems-s1"}[tok]
            return Resp(200, self.paginas[clave])
        p = ruta.split("/")   # /me/messages/<id>/attachments[/<aid>/$value]
        lista = self.msgs[p[3]]
        if len(p) == 5: return Resp(200, {"value": [{k: v for k, v in a.items() if k != "_datos"} for a in lista]})
        return Resp(200, None, next(a["_datos"] for a in lista if a["id"] == p[5]))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = str(self.tmp / "m.db"); self.con = init_db(connect(self.path))
        self.cid = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Ana', '12345678Z')").lastrowid
        self.otro = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Bea', '87654321X')").lastrowid
        self.demo = self.con.execute("INSERT INTO clientes (nombre, nif) VALUES ('Demo', ?)", (P.DEMO_NIF,)).lastrowid; self.con.commit()
        self.ms = Microsoft()
        ms = self.ms
        self.escrituras = []
        def request(sesion, metodo, url, *a, **k): self.escrituras.append((metodo, url)); raise AssertionError("solo GET")
        self.p = [mock.patch.dict(os.environ, {"TOKEN_ENC_KEY": Fernet.generate_key().decode(), "STORAGE": "local", "MS_CLIENT_ID": CID_APP,
                                               "MS_CLIENT_SECRET": SECRETO, "MS_REDIRECT_URI": "https://app.cuadrano.com/", "FACTURAS_DB": self.path,
                                               "MS_OAUTH_ENABLED": "on"}),   # apagado por defecto: estas pruebas lo encienden
                  mock.patch.object(config, "DATOS_DIR", self.tmp / "datos"),
                  mock.patch.object(P, "db", lambda: init_db(connect(self.path))),
                  mock.patch("core.db.connect", lambda *a, **k: connect(self.path)),
                  mock.patch.object(P, "sincronizar_ahora", return_value={"estado": "iniciada"}),
                  mock.patch.object(requests, "post", side_effect=ms.post),
                  mock.patch.object(requests.Session, "get", lambda s, url, params=None, timeout=None, **k: ms.get(s, url, params, timeout)),
                  mock.patch.object(requests.Session, "request", request)]
        for p in self.p: p.start()

    def tearDown(self):
        for p in reversed(self.p): p.stop()
        self.con.close()

    def conectar(self, cid=None):
        url = MO.url_autorizacion(cid or self.cid, navegador=NAV)
        state = parse_qs(urlsplit(url).query)["state"][0]
        return MO.completar({"code": "CODIGO-1", "state": state}, cid or self.cid, NAV), url

    def fila(self):
        return self.con.execute("SELECT correo, host, tipo, clave_enc, estado, fallos FROM imap_cuentas WHERE cliente_id=?", (self.cid,)).fetchone()

    def sync(self):
        return I.sincronizar_cliente(self.con, self.cid, log=lambda *a, **k: None)

    def ficheros(self):
        return sorted(k.rsplit("/", 1)[-1].split("_", 2)[-1] for k in storage.listar(f"sync/{self.cid}"))


class Autorizacion(Base):
    def test_only_read_scopes_pkce_and_single_use_state(self):
        url = MO.url_autorizacion(self.cid, navegador=NAV)
        u = urlsplit(url); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.assertEqual(f"{u.scheme}://{u.netloc}{u.path}", "https://login.microsoftonline.com/common/oauth2/v2.0/authorize")
        self.assertEqual(q["scope"].split(), ["openid", "email", "offline_access", "https://graph.microsoft.com/Mail.Read"])
        self.assertNotRegex(q["scope"], r"(?i)write|send|readbasic|\.all|user\.read")   # ni escribir ni enviar ni nada más
        self.assertEqual((q["client_id"], q["response_type"], q["redirect_uri"], q["code_challenge_method"]),
                         (CID_APP, "code", "https://app.cuadrano.com/", "S256"))
        self.assertNotIn(SECRETO, url)
        self.assertTrue(q["state"].startswith("ms."))
        verif = self.con.execute("SELECT verifier FROM oauth_states WHERE state=?", (q["state"],)).fetchone()[0]
        self.assertEqual(q["code_challenge"], base64.urlsafe_b64encode(hashlib.sha256(verif.encode()).digest()).rstrip(b"=").decode())
        ok, _ = MO.completar({"code": "C", "state": q["state"]}, self.cid, NAV)
        self.assertTrue(ok)
        url_post, cuerpo = self.ms.posts[0]
        self.assertEqual(url_post, "https://login.microsoftonline.com/common/oauth2/v2.0/token")
        self.assertEqual((cuerpo["code_verifier"], cuerpo["client_secret"], cuerpo["grant_type"]), (verif, SECRETO, "authorization_code"))
        ok, txt = MO.completar({"code": "C", "state": q["state"]}, self.cid, NAV)   # el mismo state, otra vez
        self.assertFalse(ok); self.assertIn("caducado", txt)

    def test_state_of_another_account_is_refused(self):
        url = MO.url_autorizacion(self.otro, navegador=NAV)
        ok, _ = MO.completar({"code": "C", "state": parse_qs(urlsplit(url).query)["state"][0]}, self.cid, NAV)
        self.assertFalse(ok); self.assertIsNone(self.fila())

    def test_not_configured_or_demo(self):
        with mock.patch.dict(os.environ, {"MS_CLIENT_SECRET": ""}):
            self.assertFalse(MO.disponible())
            with self.assertRaises(RuntimeError): MO.url_autorizacion(self.cid, navegador=NAV)
        with self.assertRaises(PermissionError): MO.url_autorizacion(self.demo, navegador=NAV)

    def test_google_link_keeps_microsoft_state(self):
        url = MO.url_autorizacion(self.cid, navegador=NAV)
        state = parse_qs(urlsplit(url).query)["state"][0]
        import core.google_oauth as GO
        with mock.patch.object(GO, "puede_conectar", return_value=True), mock.patch.object(GO, "_flow") as fl:
            fl.return_value.authorization_url.return_value = ("https://accounts.google.com/x", "s")
            GO.url_autorizacion(self.cid, self.con)
        self.assertIsNotNone(self.con.execute("SELECT 1 FROM oauth_states WHERE state=?", (state,)).fetchone())


class Conexion(Base):
    def test_saves_only_the_encrypted_refresh_token(self):
        (ok, txt), _ = self.conectar()
        self.assertTrue(ok, txt); self.assertIn("Outlook conectado", txt)
        correo, host, tipo, enc, est, fallos = self.fila()
        self.assertEqual((correo, host, tipo, est, fallos), ("ana@outlook.es", "graph.microsoft.com", "microsoft", "conectado", 0))
        from core.google_oauth import descifrar
        self.assertEqual(descifrar(enc), "RT-uno")
        todo = repr(self.con.execute("SELECT * FROM imap_cuentas").fetchall() + self.con.execute("SELECT * FROM oauth_states").fetchall())
        for s in ("RT-uno", "AT-uno", "CODIGO-1", SECRETO): self.assertNotIn(s, todo)
        e = I.estado(self.cid)
        self.assertEqual((e["tipo"], e["correo"]), ("microsoft", "ana@outlook.es")); self.assertNotIn(enc, repr(e))
        P.sincronizar_ahora.assert_called_with(self.cid, forzar=True)
        self.assertTrue(I.desconectar(self.cid)); self.assertIsNone(self.fila())

    def test_callback_errors_are_clear_and_save_nothing(self):
        state = parse_qs(urlsplit(MO.url_autorizacion(self.cid, navegador=NAV)).query)["state"][0]
        ok, txt = MO.completar({"error": "access_denied", "error_description": "The user has denied access", "state": state})
        self.assertFalse(ok); self.assertIn("cancelado", txt)
        ok, txt = MO.completar({"error": "access_denied", "error_description": "AADSTS90094: admin approval required", "state": state})
        self.assertIn("administrador", txt)
        self.ms.scope = "openid email offline_access"   # sin Mail.Read
        ok, txt = MO.completar({"code": "C", "state": state}, self.cid, NAV)
        self.assertFalse(ok); self.assertIn("leer el correo", txt)
        self.assertIsNone(self.fila())

    def test_outlook_password_points_to_microsoft(self):
        with mock.patch.object(I, "_abrir") as abrir:
            r = I.conectar(self.cid, "ana@hotmail.com", "una-contraseña")
        self.assertFalse(r["ok"]); self.assertIn("Conectar con Microsoft", r["error"]); abrir.assert_not_called()


class Apagado(Base):
    """MS_OAUTH_ENABLED apagado (por defecto): aunque haya config de Azure, ni se ofrece, ni se acepta la vuelta, ni se escanea."""
    def test_off_by_default_even_with_azure_config(self):
        (ok, _), _ = self.conectar()   # una cuenta conectada cuando estaba encendido
        self.assertTrue(ok)
        os.environ.pop("MS_OAUTH_ENABLED")
        self.assertFalse(MO.disponible())
        with self.assertRaises(RuntimeError): MO.url_autorizacion(self.cid, navegador=NAV)
        ok, txt = MO.completar({"code": "C", "state": "ms.loquesea"}, self.cid, NAV)
        self.assertFalse(ok); self.assertIn("IMAP", txt)
        self.assertEqual(I.cuentas(self.con), [])                     # el trabajo de cada hora no la mira
        n = len(self.ms.posts)
        self.assertEqual(self.sync()["estado"], "sin_cuenta"); self.assertEqual(len(self.ms.posts), n)   # ni pide tokens

    def test_outlook_connects_by_imap_when_off(self):
        os.environ.pop("MS_OAUTH_ENABLED")
        with mock.patch.object(I, "_abrir", side_effect=I.ErrorIMAP("red", "outlook.office365.com")) as abrir:
            r = I.conectar(self.cid, "ana@hotmail.com", "contraseña-de-aplicacion")
        abrir.assert_called_once_with("outlook.office365.com", 993)   # IMAP en el 993, no «Conectar con Microsoft»
        self.assertNotIn("Conectar con Microsoft", r["error"])
        self.assertIn("contraseña de aplicación", I.ErrorIMAP("credenciales", "outlook.office365.com").mensaje())


class Escaneo(Base):
    def test_delta_backfill_then_only_new_mail(self):
        self.conectar()
        r = self.sync()
        self.assertEqual((r["estado"], r["nuevos"]), ("ok", 3))
        self.assertEqual(self.ficheros(), ["emitida_9.pdf", "factura.xml", "factura_mayo.pdf"])   # sin logo, .exe ni correo adjunto
        pedidos = [u for _, u, _, _ in self.ms.peticiones]
        self.assertFalse([u for u in pedidos if "/m2/" in u])   # sin adjuntos: ni se miran
        primera = self.ms.peticiones[0]
        self.assertEqual(primera[1], f"{G}/me/mailFolders/inbox/messages/delta")
        desde = I.inicio_backfill(__import__("datetime").date.today()).isoformat()
        self.assertEqual(primera[2], {"$select": "hasAttachments,receivedDateTime", "$filter": f"receivedDateTime ge {desde}T00:00:00Z"})
        self.assertEqual(primera[3], "Bearer AT-2")   # access token recién pedido con el refresh token
        guardado = dict(self.con.execute("SELECT carpeta, delta FROM imap_carpetas WHERE cliente_id=?", (self.cid,)).fetchall())
        self.assertTrue(guardado["inbox"].endswith("$deltatoken=d1") and guardado["sentitems"].endswith("$deltatoken=s1"))
        from core.google_oauth import descifrar
        self.assertEqual(descifrar(self.fila()[3]), "RT-2")   # Microsoft rota el refresh token: se guarda el nuevo
        self.ms.peticiones.clear()
        self.assertEqual(self.sync()["nuevos"], 1)
        self.assertEqual(self.ms.peticiones[0][1], f"{G}/me/mailFolders/inbox/messages/delta?$deltatoken=d1")
        self.assertIn("factura_junio.pdf", self.ficheros())
        self.assertTrue(all("/m1/" not in u and "/m4/" not in u for _, u, _, _ in self.ms.peticiones))   # lo ya visto, no

    def test_only_get_to_graph(self):
        self.conectar(); self.sync(); self.sync()
        self.assertEqual(self.escrituras, [])                                       # ni POST ni PATCH ni DELETE a Graph
        self.assertTrue(self.ms.peticiones and all(m == "GET" and u.startswith(G) for m, u, _, _ in self.ms.peticiones))
        self.assertTrue(all(u == f"{MO.AUTORIDAD}/token" for u, _ in self.ms.posts))  # el único POST: pedir tokens
        with self.assertRaises(PermissionError): MM._Graph("x").get("https://evil.example/me/messages")

    def test_revoked_permission_three_times_disconnects(self):
        self.conectar()
        self.ms.token_error = "invalid_grant"
        self.assertEqual([self.sync()["estado"] for _ in range(3)], ["auth", "auth", "desconectado"])
        self.assertEqual(I.estado(self.cid)["estado"], "desconectado"); self.assertEqual(I.cuentas(self.con), [])
        n = len(self.ms.posts)
        self.assertEqual(self.sync()["estado"], "sin_cuenta"); self.assertEqual(len(self.ms.posts), n)   # ya no se intenta

    def test_throttling_and_expired_delta(self):
        self.conectar()
        self.ms.estado_graph["/me/mailFolders/inbox/messages/delta"] = 429
        r = self.sync()
        self.assertEqual((r["estado"], r["error"]), ("error", "ocupado"))
        self.assertEqual(self.fila()[5], 0)   # esperar no es una contraseña mala
        del self.ms.estado_graph["/me/mailFolders/inbox/messages/delta"]
        self.sync()
        self.ms.estado_graph["/me/mailFolders/inbox/messages/delta"] = 410   # el deltaLink guardado caduca
        self.sync()
        self.assertIsNone(self.con.execute("SELECT delta FROM imap_carpetas WHERE carpeta='inbox'").fetchone()[0])
        del self.ms.estado_graph["/me/mailFolders/inbox/messages/delta"]; self.ms.peticiones.clear()
        self.assertEqual(self.sync()["nuevos"], 0)   # vuelve a empezar desde la ventana inicial, sin duplicados
        self.assertIn("$filter", self.ms.peticiones[0][2])

    def test_hourly_job_reads_outlook_with_google_scan_off(self):
        self.conectar()
        os.environ.pop("GOOGLE_SCAN", None)
        with mock.patch.object(P, "procesar", return_value="gasto") as proc:
            res = P.sincronizar(self.con, log=lambda *a, **k: None)
        self.assertEqual((res[self.cid]["imap"], res[self.cid]["procesados"]), ("ok", 3))
        self.assertTrue(all("/outlook_" in str(c.args[0]).replace("\\", "/") for c in proc.call_args_list))


class SinFugas(Base):
    def test_tokens_and_secret_never_in_logs(self):
        buf, notas = io.StringIO(), []
        h = logging.StreamHandler(buf); raiz = logging.getLogger(); nivel = raiz.level
        raiz.addHandler(h); raiz.setLevel(logging.DEBUG)
        anota = lambda *a, **k: notas.append(" ".join(map(str, a)))
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                self.conectar()
                I.sincronizar_cliente(self.con, self.cid, log=anota)
                self.ms.estado_graph["/me/mailFolders/inbox/messages/delta"] = 429
                I.sincronizar_cliente(self.con, self.cid, log=anota)
                self.ms.token_error = "invalid_grant"
                for _ in range(3): I.sincronizar_cliente(self.con, self.cid, log=anota)
                MO.completar({"error": "access_denied", "state": "ms.x"})
        finally:
            raiz.removeHandler(h); raiz.setLevel(nivel)
        todo = buf.getvalue() + out.getvalue() + err.getvalue() + "\n".join(notas)
        self.assertTrue(todo)
        for s in ("AT-uno", "AT-2", "RT-uno", "RT-2", "CODIGO-1", SECRETO, "Bearer"):
            self.assertNotIn(s, todo)


if __name__ == "__main__":
    unittest.main()
