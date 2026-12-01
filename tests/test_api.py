"""API v1 (api/, redesign/API_CONTRACT.md) con el cliente de pruebas de Starlette y una BD temporal (nunca facturas.db):
sesión por cookie HttpOnly en .cuadrano.com, CSRF por Origin, 2FA, onboarding (NIF), facturas (lista, filtros, editar,
confirmar, descartar, recuperar, IDOR), resumen e impuestos con la misma lógica que la app, exportaciones sin fórmulas,
fuentes y trabajos, Google (solo openid/email/profile), plan y la demo de solo lectura."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import base64, io, json, os, sys, tempfile, time, unittest, zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
import pandas  # noqa: F401  antes de mock.patch.dict(sys.modules): al restaurarlo no se descarga numpy (no se puede cargar dos veces)
from starlette.testclient import TestClient
import config
from core import auth, billing, storage
from core.db import connect, init_db

APP = "https://app.cuadrano.com"
PW = "contraseña123"
CLIENTE = json.dumps({"web": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "GOCSPX-x"}})


def jwt(**c):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{b({'alg': 'RS256'})}.{b(c)}.firma"


def _nif_de(email: str) -> str:
    """DNI válido distinto por correo (el alta exige NIF y no puede repetirse entre cuentas)."""
    import hashlib
    n = int(hashlib.sha256(email.encode()).hexdigest(), 16) % 10**8
    return f"{n:08d}" + "TRWAGMYFPDXBNJZSQVHLCKE"[n % 23]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = str(self.tmp / "api.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path, "STORAGE": "local", "API_PUBLIC_URL": "https://api.cuadrano.com/v1",
                                                "API_APP_URL": APP, "OAUTH_REDIRECT_URI": f"{APP}/", "GOOGLE_OAUTH_CLIENT_JSON": CLIENTE,
                                                "GOOGLE_LOGIN_ENABLED": "on", "INBOUND_EMAIL_SECRET": "x", "EARLY_BIRD_LIMIT": "100"})
        self.env.start()
        for k in ("RESEND_API_KEY", "STRIPE_SECRET_KEY", "GOOGLE_SCAN"): os.environ.pop(k, None)
        self.datos = mock.patch.object(config, "DATOS_DIR", self.tmp / "datos"); self.datos.start()
        import core   # test_earlybird deja un core.billing de mentira en sys.modules para todo el proceso: aquí, el de verdad
        self.bill = [mock.patch.dict(sys.modules, {"core.billing": billing}), mock.patch.object(core, "billing", billing)]
        for p in self.bill: p.start()
        from api.main import crear_app
        self.c = TestClient(crear_app(), base_url="https://api.cuadrano.com")

    def tearDown(self):
        for p in reversed(self.bill): p.stop()
        self.datos.stop(); self.env.stop()

    def alta(self, email="ana@gmail.com", nif="12345678Z", cliente=None):
        c = cliente or self.c
        r = c.post("/v1/auth/register", json={"name": "Ana Jardines", "email": email, "password": PW, "acepta_terminos": True,
                                              "nif": nif or _nif_de(email)})
        self.assertEqual(r.status_code, 200, r.text)
        u = auth.usuario_por_email(email, db=self.path)
        if not nif: self.sql("UPDATE clientes SET nif=NULL WHERE id=?", (u["cliente_id"],))   # como un alta con Google, aún sin NIF
        return u

    def sql(self, q, p=()):
        c = connect(self.path)
        try:
            r = c.execute(q, p).fetchall(); c.commit(); return r
        finally: c.close()

    def factura(self, cid, **k):
        d = {"hash": os.urandom(8).hex(), "cliente_id": cid, "archivo": "upload_abcd1234_f.pdf", "origen": "upload", "tipo": "gasto",
             "fecha": "2026-08-10", "anio": 2026, "trimestre": 3, "emisor_nombre": "Viveros Martín S.L.", "emisor_nif": "B12345678",
             "receptor_nif": "12345678Z", "receptor_nombre": "", "base": 100.0, "iva": 21.0, "irpf": 0.0, "total": 121.0, "cuadra": 1,
             "revisada": 0, "confianza": 0.95, "motivo": None, **k}
        c = connect(self.path)
        try:
            cur = c.execute(f"INSERT INTO facturas ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})", tuple(d.values())); c.commit()
            return cur.lastrowid
        finally: c.close()


class Sesion(Base):
    def test_register_login_logout_and_cookie(self):
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": True, "nif": _nif_de("ana@gmail.com")})
        self.assertEqual(r.json(), {"ok": True, "plan": "free", "checkout": False, "checkout_pendiente": None})
        ck = r.headers["set-cookie"].lower()
        for x in ("cq_api=", "httponly", "secure", "samesite=lax", "domain=.cuadrano.com", "max-age=2592000"): self.assertIn(x, ck)
        me = self.c.get("/v1/me").json()
        self.assertEqual((me["email"], me["name"], me["nif"], me["plan"], me["authProviders"], me["vatRegime"]),
                         ("ana@gmail.com", "Ana", _nif_de("ana@gmail.com"), "pro", ["password"], "general"))
        self.assertTrue(me["trial"]["active"]); self.assertFalse(me["needsNif"]); self.assertEqual(me["basePlan"], "gratis")   # alta con NIF: empieza la prueba de Pro
        self.assertTrue(self.c.patch("/v1/me", json={"vatRegime": "general"}).json()["forwardingAddress"].startswith("facturas+"))
        self.assertEqual(self.c.patch("/v1/me", json={"nif": "12345678Z"}).json()["error"]["code"], "code_required")   # cambiar el NIF: con código (core.fiscal)
        self.assertEqual(self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": True, "nif": "87654321X"}).json()["error"]["code"], "email_taken")   # otro NIF: el que choca es el correo
        self.assertEqual(self.c.post("/v1/auth/logout").status_code, 204)
        r = self.c.get("/v1/me"); self.assertEqual(r.status_code, 401); self.assertIn("Vuelve a entrar", r.json()["error"]["message_es"])
        self.assertEqual(self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW}).status_code, 200)
        self.assertEqual(self.c.get("/v1/me").status_code, 200)

    def test_bad_passwords_and_lockout(self):
        r = self.c.post("/v1/auth/register", json={"name": "A", "email": "b@gmail.com", "password": "corta", "acepta_terminos": True, "nif": _nif_de("b@gmail.com")})
        self.assertEqual(r.status_code, 400); self.assertIn("10 caracteres", r.json()["error"]["message_es"])
        self.alta(nif=None)
        self.c.cookies.clear()
        for _ in range(5): self.assertEqual(self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": "mal"}).json()["error"]["code"], "invalid_credentials")
        self.assertEqual(self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW}).status_code, 429)

    def test_two_step_code(self):
        u = self.alta(nif=None)
        sec, _ = auth.totp_nuevo(u["id"], db=self.path); auth.totp_activar(u["id"], auth._totp(sec, int(time.time() // 30)), db=self.path)
        self.c.cookies.clear()
        r = self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "totp_required")); self.assertNotIn("set-cookie", r.headers)
        self.assertEqual(self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW, "code": "000000"}).json()["error"]["code"], "invalid_code")
        r = self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW, "code": auth._totp(sec, int(time.time() // 30) + 1)})
        self.assertEqual(r.status_code, 200, r.text)

    def test_csrf_origin_and_cors(self):
        self.alta(nif=None)
        r = self.c.patch("/v1/me", json={"name": "X"}, headers={"Origin": "https://evil.example"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "forbidden_origin"))
        self.assertEqual(self.c.patch("/v1/me", json={"name": "Ana"}, headers={"Origin": APP}).status_code, 200)
        pre = self.c.options("/v1/me", headers={"Origin": APP, "Access-Control-Request-Method": "PATCH", "Access-Control-Request-Headers": "content-type"})
        self.assertEqual(pre.headers.get("access-control-allow-origin"), APP); self.assertEqual(pre.headers.get("access-control-allow-credentials"), "true")
        pre = self.c.options("/v1/me", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "PATCH"})
        self.assertNotEqual(pre.headers.get("access-control-allow-origin"), "https://evil.example")

    def test_forgot_and_reset(self):
        self.alta(nif=None)
        with mock.patch("core.mailer.enviar") as env:
            self.assertEqual(self.c.post("/v1/auth/password/forgot", json={"email": "ana@gmail.com"}).json(), {"ok": True})
            self.assertEqual(self.c.post("/v1/auth/password/forgot", json={"email": "nadie@gmail.com"}).json(), {"ok": True})
        enlace = env.call_args.args[2].split("\n")[3]
        self.assertTrue(enlace.startswith(f"{APP}/restablecer?token="), enlace)
        tok = enlace.split("token=")[1]
        self.assertEqual(self.c.post("/v1/auth/password/reset", json={"token": tok, "password": "nuevaClave2026"}).json(), {"ok": True})
        self.assertEqual(self.c.post("/v1/auth/password/reset", json={"token": tok, "password": "nuevaClave2026"}).json()["error"]["code"], "invalid_token")
        self.assertEqual(self.c.get("/v1/me").status_code, 401)   # restablecer cierra las sesiones

    def test_onboarding_nif(self):
        self.alta(nif=None)
        self.assertEqual(self.c.patch("/v1/me", json={"nif": "12345678A"}).json()["error"]["code"], "invalid_nif")
        me = self.c.patch("/v1/me", json={"nif": "12345678-z", "vatRegime": "exento", "name": "Jardines Ana"}).json()
        self.assertEqual((me["nif"], me["vatRegime"], me["name"]), ("12345678Z", "exento", "Jardines Ana"))
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", nif=None, cliente=otro)
        self.assertEqual(otro.patch("/v1/me", json={"nif": "12345678Z"}).json()["error"]["code"], "nif_taken")

    def test_delete_invoices_scoped_and_discards_file(self):
        u = self.alta(); cid = u["cliente_id"]
        for a in ("a.pdf", "b.pdf", "c.pdf"):
            self.sql("INSERT INTO facturas (cliente_id, archivo, tipo, fecha) VALUES (?,?,'gasto','2026-10-01')", (cid, a))
            storage.guardar(f"sync/{cid}/{a}", b"%PDF")
        ids = {a: r for r, a in self.sql("SELECT rowid, archivo FROM facturas WHERE cliente_id=?", (cid,))}
        self.assertEqual(self.c.delete(f"/v1/invoices/{ids['a.pdf']}").json(), {"ok": True, "deleted": 1})
        self.assertTrue(storage.descartado(f"sync/{cid}/a.pdf")); self.assertFalse(storage.existe(f"sync/{cid}/a.pdf"))
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", nif="X1234567L", cliente=otro)
        self.assertEqual(otro.delete(f"/v1/invoices/{ids['b.pdf']}").status_code, 404)   # de otra cuenta
        self.assertEqual(otro.post("/v1/invoices/delete", json={"ids": [ids["b.pdf"]]}).json(), {"ok": True, "deleted": 0})
        self.assertEqual(self.c.post("/v1/invoices/delete", json={"ids": [ids["b.pdf"], ids["c.pdf"]]}).json(), {"ok": True, "deleted": 2})
        self.assertEqual(self.c.post("/v1/invoices/delete", json={"ids": "x"}).json()["error"]["code"], "invalid_ids")

    def test_google_sources_callback_error_codes(self):
        self.alta()
        url = "/v1/sources/google/callback"
        loc = lambda q: self.c.get(url, params=q, follow_redirects=False).headers["location"]
        self.assertIn("error=access_denied", loc({"error": "access_denied", "state": "x"}))
        with mock.patch.object(config, "google_sync_enabled", return_value=True), mock.patch.object(config, "escaneo_google", return_value=False):
            self.assertIn("error=scan_off", loc({"code": "c", "state": "x"}))
        with mock.patch.object(config, "google_sync_enabled", return_value=True), mock.patch.object(config, "escaneo_google", return_value=True), \
             mock.patch("core.pipeline.sincronizar_ahora") as scan:
            self.assertIn("error=state_expired", loc({"code": "c", "state": "no-existe"}))
            from core import google_oauth
            with mock.patch.object(google_oauth, "callback", side_effect=PermissionError("sin plaza")):
                self.assertIn("error=no_slot", loc({"code": "c", "state": "x"}))
            with mock.patch.object(google_oauth, "callback", side_effect=RuntimeError("Google")):
                self.assertIn("error=google", loc({"code": "c", "state": "x"}))
            scan.assert_not_called()

    def test_google_login_access_denied(self):
        loc = self.c.get("/v1/auth/google/callback", params={"error": "access_denied", "state": "gl-x"}, follow_redirects=False).headers["location"]
        self.assertIn("error=access_denied", loc)
        loc = self.c.get("/v1/auth/google/callback", params={"error": "server_error", "state": "gl-x"}, follow_redirects=False).headers["location"]
        self.assertIn("error=google_login", loc)

    def test_usage(self):
        self.assertEqual(self.c.get("/v1/usage").status_code, 401)
        u = self.alta()
        self.sql("UPDATE pruebas_pro SET inicio=0")   # sin la prueba de Pro: límite del plan Gratis
        self.assertEqual({k: v for k, v in self.c.get("/v1/usage").json().items() if k in ("usadas", "limite", "pct")}, {"usadas": 0, "limite": 10, "pct": 0.0})
        from core import pipeline as P
        self.sql("CREATE TABLE IF NOT EXISTS facturas_uso (cliente_id INTEGER NOT NULL, mes TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, "
                 "PRIMARY KEY (cliente_id, mes))")
        self.sql("INSERT INTO facturas_uso VALUES (?,?,8)", (u["cliente_id"], P._mes_madrid()))
        self.sql("INSERT INTO facturas_uso VALUES (?,?,5)", (u["cliente_id"] + 999, P._mes_madrid()))   # otra cuenta: no cuenta
        self.assertEqual({k: v for k, v in self.c.get("/v1/usage", params={"cliente_id": u["cliente_id"] + 999}).json().items() if k in ("usadas", "limite", "pct")},
                         {"usadas": 8, "limite": 10, "pct": 80.0})   # el parámetro se ignora: sale de la sesión

    def test_empty_account_numbers(self):
        self.alta()
        s = self.c.get("/v1/summary", params={"year": 2026, "q": 3})
        self.assertEqual((s.status_code, s.json()["setAside"], s.json()["toReview"]), (200, 0.0, 0))
        t = self.c.get("/v1/taxes", params={"year": 2026, "q": 3})
        self.assertEqual(t.status_code, 200, t.text); self.assertEqual([m["result"] for m in t.json()], [0.0, 0.0])
        self.assertEqual(self.c.get("/v1/invoices").json(), {"items": [], "total": 0})
        self.assertEqual(self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "xlsx"}).status_code, 200)

    def test_delete_me(self):
        self.alta(nif=None)
        self.assertEqual(self.c.request("DELETE", "/v1/me").json()["error"]["code"], "password_required")
        r = self.c.request("DELETE", "/v1/me", json={"password": PW})
        self.assertEqual(r.status_code, 204); self.assertIsNone(auth.usuario_por_email("ana@gmail.com", db=self.path))


class Facturas(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        self.ing = self.factura(self.cid, tipo="ingreso", emisor_nif="12345678Z", emisor_nombre="Ana", receptor_nif="B46000001",
                                receptor_nombre="Hotel Las Arenas", base=1000.0, iva=210.0, irpf=150.0, total=1060.0, fecha="2026-08-01")
        self.gas = self.factura(self.cid, confianza=0.5, motivo="Lectura dudosa", fecha="2026-08-12")
        self.nof = self.factura(self.cid, tipo="no_factura", emisor_nombre="Boletín", fecha="2026-08-15")

    def test_list_filters_and_shape(self):
        r = self.c.get("/v1/invoices").json()
        self.assertEqual([i["id"] for i in r["items"]], [str(self.gas), str(self.ing)])   # sin descartadas, más nuevas primero
        g = next(i for i in r["items"] if i["id"] == str(self.gas))
        self.assertEqual({k: g[k] for k in ("kind", "status", "issuer", "issuerNif", "base", "vatRate", "vat", "total", "source", "reason")},
                         {"kind": "gasto", "status": "por_revisar", "issuer": "Viveros Martín S.L.", "issuerNif": "B12345678", "base": 100.0,
                          "vatRate": 21.0, "vat": 21.0, "total": 121.0, "source": "subida", "reason": "Lectura dudosa."})
        i = next(i for i in r["items"] if i["id"] == str(self.ing))
        self.assertEqual((i["issuer"], i["issuerNif"], i["status"]), ("Hotel Las Arenas", "B46000001", "confirmada"))   # la contraparte
        self.assertTrue(i["fileUrl"].endswith(f"/v1/invoices/{self.ing}/file"))
        ids = lambda **q: [x["id"] for x in self.c.get("/v1/invoices", params=q).json()["items"]]  # noqa: E731
        self.assertEqual(ids(status="por_revisar"), [str(self.gas)])
        self.assertEqual(ids(status="descartada"), [str(self.nof)])
        self.assertEqual(ids(kind="ingreso"), [str(self.ing)])
        self.assertEqual(ids(q="viveros"), [str(self.gas)])
        self.assertEqual(ids(**{"from": "2026-08-05", "to": "2026-08-31"}), [str(self.gas)])
        self.assertEqual(self.c.get("/v1/invoices", params={"status": "x"}).status_code, 400)

    def test_pagination(self):
        for d in range(60): self.factura(self.cid, fecha=f"2026-07-{1 + d % 28:02d}")
        p1 = self.c.get("/v1/invoices").json(); self.assertEqual((len(p1["items"]), p1["next"]), (50, "50"))
        p2 = self.c.get("/v1/invoices", params={"cursor": p1["next"]}).json()
        self.assertEqual(len(p2["items"]), 12); self.assertNotIn("next", p2)
        self.assertFalse({x["id"] for x in p1["items"]} & {x["id"] for x in p2["items"]})

    def test_edit_confirm_discard_restore_with_audit(self):
        r = self.c.patch(f"/v1/invoices/{self.gas}", json={"issuer": "Viveros Martín SL", "total": 125.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.sql("SELECT emisor_nombre, total, cuadra, revisada FROM facturas WHERE rowid=?", (self.gas,))[0], ("Viveros Martín SL", 125.0, 0, 0))
        self.assertEqual(r.json()["status"], "por_revisar")   # no cuadra y no está revisada
        r = self.c.post(f"/v1/invoices/{self.gas}/confirm", json={"total": 121.0})
        self.assertEqual(r.json()["status"], "confirmada")
        self.assertEqual(self.sql("SELECT cuadra, revisada FROM facturas WHERE rowid=?", (self.gas,))[0], (1, 1))
        self.assertEqual(self.c.post(f"/v1/invoices/{self.gas}/discard").json()["status"], "descartada")
        self.assertEqual(self.c.post(f"/v1/invoices/{self.gas}/restore").json()["status"], "por_revisar")
        acciones = [a for (a,) in self.sql("SELECT accion FROM facturas_cambios WHERE factura_rowid=? ORDER BY ts", (self.gas,))]
        self.assertEqual(acciones, ["editada", "confirmada", "no es factura", "es factura"])

    def test_other_accounts_invoices_are_invisible(self):
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", "87654321X", cliente=otro)
        for m, p in (("GET", f"/v1/invoices/{self.ing}"), ("PATCH", f"/v1/invoices/{self.ing}"), ("POST", f"/v1/invoices/{self.ing}/confirm"),
                     ("POST", f"/v1/invoices/{self.ing}/discard"), ("GET", f"/v1/invoices/{self.ing}/file")):
            self.assertEqual(otro.request(m, p, json={"total": 1} if m != "GET" else None).status_code, 404, p)
        self.assertEqual(self.sql("SELECT total FROM facturas WHERE rowid=?", (self.ing,))[0][0], 1060.0)

    def test_summary_and_taxes_match_the_app(self):
        s = self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()
        # la del 50 % de confianza no cuenta: 303 = 210; 130 = 20 % x 1000 - 150 retenido = 50
        self.assertEqual({k: s[k] for k in ("vatDue", "irpfDue", "setAside", "income", "expenses", "toReview", "invoiceCount")},
                         {"vatDue": 210.0, "irpfDue": 50.0, "setAside": 260.0, "income": 1000.0, "expenses": 0.0, "toReview": 1, "invoiceCount": 2})
        self.assertEqual(s["quarter"], {"year": 2026, "q": 3, "deadline": "2026-10-20"})
        self.c.post(f"/v1/invoices/{self.gas}/confirm")
        t = {m["model"]: m for m in self.c.get("/v1/taxes", params={"year": 2026, "q": 3}).json()}
        cajas = {b["box"]: b["value"] for b in t["303"]["boxes"]}
        self.assertEqual((cajas["07"], cajas["09"], cajas["28"], cajas["29"], cajas["71"], t["303"]["result"]), (1000.0, 210.0, 100.0, 21.0, 189.0, 189.0))
        c130 = {b["box"]: b["value"] for b in t["130"]["boxes"]}
        self.assertEqual((c130["01"], c130["02"], c130["03"], c130["04"], c130["06"], t["130"]["result"]), (1000.0, 100.0, 900.0, 180.0, 150.0, 30.0))
        self.assertFalse(t["303"]["filed"])
        self.assertTrue(self.c.post("/v1/taxes/303/filed", json={"year": 2026, "q": 3, "filed": True}).json()["filed"])
        self.assertTrue(next(m for m in self.c.get("/v1/taxes", params={"year": 2026, "q": 3}).json() if m["model"] == "303")["filed"])
        self.assertEqual(self.c.get("/v1/summary", params={"year": 2026, "q": 9}).status_code, 400)

    def test_exports_have_no_formulas(self):
        self.factura(self.cid, emisor_nombre="=HYPERLINK(\"http://evil\")", fecha="2026-08-20")
        csv_ = self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "csv"})
        self.assertEqual(csv_.status_code, 200); self.assertIn("'=HYPERLINK", csv_.content.decode("utf-8-sig"))
        import openpyxl
        x = self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "xlsx"})
        ws = openpyxl.load_workbook(io.BytesIO(x.content)).active
        self.assertFalse([c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=")])
        storage.guardar(f"sync/{self.cid}/upload_abcd1234_f.pdf", b"%PDF-1.4 x")
        z = zipfile.ZipFile(io.BytesIO(self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "zip"}).content))
        self.assertIn("documentos/upload_abcd1234_f.pdf", z.namelist())
        self.assertEqual(self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "pdf"}).json()["error"]["code"], "format_unavailable")

    def test_original_file(self):
        self.assertEqual(self.c.get(f"/v1/invoices/{self.ing}/file").json()["error"]["code"], "file_not_found")
        storage.guardar(f"sync/{self.cid}/upload_abcd1234_f.pdf", b"%PDF-1.4 x")
        r = self.c.get(f"/v1/invoices/{self.ing}/file")
        self.assertEqual((r.status_code, r.headers["content-type"], r.content), (200, "application/pdf", b"%PDF-1.4 x"))
        self.assertIn('inline; filename="f.pdf"', r.headers["content-disposition"]); self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_upload_uses_the_pipeline_and_limits(self):
        def ingest(cid, path, origen="upload", con=None):
            rid = self.factura(cid, archivo=f"upload_00000000_{Path(path).name}", emisor_nombre="Subida", fecha="2026-08-30")
            return {"estado": "ok", "factura_id": rid, "duplicado": False, "motivo": None}
        with mock.patch("core.pipeline.ingest_file", side_effect=ingest) as ing:
            r = self.c.post("/v1/invoices/upload", files=[("files", ("f1.pdf", b"%PDF-1.4 a", "application/pdf")),
                                                          ("files", ("virus.exe", b"MZ", "application/octet-stream"))])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([i["issuer"] for i in r.json()["items"]], ["Subida"]); self.assertEqual(r.json()["skipped"][0]["name"], "virus.exe")
        self.assertEqual(ing.call_args.kwargs["origen"], "upload")
        with mock.patch("core.subidas.cupo", return_value=(0, 10, 10, "Has llegado al límite de 10 subidas de este mes.")):
            self.assertEqual(self.c.post("/v1/invoices/upload", files=[("files", ("f.pdf", b"%PDF", "application/pdf"))]).status_code, 429)


class Fuentes(Base):
    def test_sources_imap_and_jobs(self):
        self.alta(nif=None)
        tipos = [s["type"] for s in self.c.get("/v1/sources").json()]
        self.assertEqual(tipos, ["reenvio", "telegram", "subida"])
        with mock.patch("core.imap_sync.probar", return_value={"ok": True, "found": 23, "folders": ["INBOX", "[Gmail]/Enviados"]}) as p:
            r = self.c.post("/v1/sources/imap/test", json={"host": "imap.gmail.com", "port": 993, "user": "ana@gmail.com", "password": "x"})
        self.assertEqual(r.json(), {"ok": True, "found": 23, "folders": ["INBOX", "[Gmail]/Enviados"]}); p.assert_called_once_with("ana@gmail.com", "x", "imap.gmail.com", 993)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM imap_cuentas")[0][0], 0)   # probar no guarda nada
        from core import imap_sync
        with mock.patch("core.imap_sync.probar", side_effect=imap_sync.ErrorIMAP("puerto")):
            r = self.c.post("/v1/sources/imap/test", json={"host": "imap.gmail.com", "port": 143, "user": "ana@gmail.com", "password": "x"})
        self.assertEqual(r.status_code, 400); self.assertIn("993", r.json()["error"]["message_es"])
        self.assertEqual(self.c.post("/v1/sources/imap", json={"host": "imap.gmail.com", "port": 993, "user": "ana@gmail.com", "password": "x"}).json()["error"]["code"], "nif_required")
        self.c.patch("/v1/me", json={"nif": "12345678Z"})
        def conectar(cid, user, pw, host, port):
            from core.imap_sync import guardar_cuenta
            c = connect(self.path); guardar_cuenta(c, cid, user, host, 993, pw); c.close()
            return {"ok": True}
        with mock.patch.dict(os.environ, {"TOKEN_ENC_KEY": __import__("cryptography.fernet").fernet.Fernet.generate_key().decode()}), \
             mock.patch("core.imap_sync.conectar", side_effect=conectar):
            s = self.c.post("/v1/sources/imap", json={"host": "imap.gmail.com", "port": 993, "user": "ana@gmail.com", "password": "x", "folders": ["INBOX"]}).json()
            self.assertEqual((s["id"], s["label"], s["active"]), ("imap", "ana@gmail.com", True)); self.assertNotIn("password", json.dumps(s))
            self.assertFalse(self.c.patch("/v1/sources/imap", json={"active": False}).json()["active"])
            self.assertEqual(self.c.patch("/v1/sources/telegram", json={"active": False}).json()["error"]["code"], "not_supported")
            with mock.patch("core.pipeline.sincronizar", side_effect=lambda c, solo=None, log=None, **k: time.sleep(0.2) or {}):
                j = self.c.post("/v1/sources/imap/sync").json()["jobId"]
                self.assertEqual(self.c.post("/v1/sources/imap/sync").json()["jobId"], j)   # una a la vez
                for _ in range(50):
                    st = self.c.get(f"/v1/jobs/{j}").json()
                    if st["state"] != "running": break
                    time.sleep(0.05)
            self.assertEqual((st["state"], st["found"], st["processed"], st["total"]), ("done", 0, 0, 0))
            self.assertEqual(self.c.request("DELETE", "/v1/sources/imap").status_code, 204)
        self.assertNotIn("imap", [s["type"] for s in self.c.get("/v1/sources").json()])
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", nif=None, cliente=otro)
        self.assertEqual(otro.get(f"/v1/jobs/{j}").status_code, 404)   # el trabajo de otra cuenta no se ve

    def test_google_beta_is_founders_only(self):
        u = self.alta(nif=None); auth.set_plan(u["id"], "pro", db=self.path)   # Gmail/Drive: Pro; un rechazo vuelve a /ajustes, no es JSON
        with mock.patch("core.google_oauth.puede_conectar", return_value=False):
            r = self.c.get("/v1/sources/google/connect", follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (302, "https://app.cuadrano.com/ajustes?error=no_slot#fuentes"))
        with mock.patch("core.google_oauth.puede_conectar", return_value=True), \
             mock.patch("core.google_oauth.url_autorizacion", return_value="https://accounts.google.com/x") as ua:
            r = self.c.get("/v1/sources/google/connect", follow_redirects=False)
        self.assertEqual((r.status_code, r.headers["location"]), (302, "https://accounts.google.com/x"))
        self.assertEqual(ua.call_args.kwargs["redirect_uri"], "https://api.cuadrano.com/v1/sources/google/callback")


class Google(Base):
    def test_sign_in_with_google_creates_the_account(self):
        r = self.c.get("/v1/auth/google/start", params={"next": "//evil.example/x", "acepta_terminos": "true"}, follow_redirects=False)
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
        self.assertEqual((q["scope"], q["redirect_uri"]), ("openid email profile", "https://api.cuadrano.com/v1/auth/google/callback"))
        claims = {"iss": "https://accounts.google.com", "aud": "cid.apps.googleusercontent.com", "exp": time.time() + 600, "nonce": q["nonce"],
                  "sub": "777", "email": "cris@gmail.com", "email_verified": True, "name": "Cris"}
        with mock.patch.object(requests, "post", return_value=mock.Mock(status_code=200, json=lambda: {"id_token": jwt(**claims)})) as post:
            r = self.c.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
        self.assertEqual(post.call_args.kwargs["data"]["redirect_uri"], "https://api.cuadrano.com/v1/auth/google/callback")
        self.assertEqual((r.status_code, r.headers["location"]), (302, f"{APP}/")); self.assertIn("cq_api=", r.headers["set-cookie"])
        me = self.c.get("/v1/me").json()
        self.assertEqual((me["email"], me["name"], me["nif"], me["authProviders"]), ("cris@gmail.com", "Cris", "", ["google"]))

    def test_login_and_gmail_use_separate_clients(self):
        login = json.dumps({"web": {"client_id": "163-login.apps.googleusercontent.com", "client_secret": "GOCSPX-login"}})
        with mock.patch.dict(os.environ, {"GOOGLE_LOGIN_CLIENT_JSON": login}):
            r = self.c.get("/v1/auth/google/start", follow_redirects=False)
            self.assertEqual(parse_qs(urlsplit(r.headers["location"]).query)["client_id"], ["163-login.apps.googleusercontent.com"])
            import core.google_oauth as GO
            self.assertEqual(GO._client_config()["web"]["client_id"], "cid.apps.googleusercontent.com")   # Gmail/Drive: el de siempre

    def test_google_errors_go_back_to_sign_in(self):
        r = self.c.get("/v1/auth/google/callback", params={"code": "c", "state": "gl.nada"}, follow_redirects=False)
        self.assertTrue(r.headers["location"].startswith(f"{APP}/entrar?error=google_login")); self.assertNotIn("set-cookie", r.headers)


class Terminos(Base):
    def test_register_requires_terms_and_stores_server_time(self):
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (400, "terms_required"))
        self.assertIn("Términos", r.json()["error"]["message_es"]); self.assertIsNone(auth.usuario_por_email("ana@gmail.com", db=self.path))
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": "true"})
        self.assertEqual(r.status_code, 400)   # solo el booleano true
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": True, "nif": _nif_de("ana@gmail.com"),
                                                   "terminos_aceptados_en": "1999-01-01T00:00:00Z", "plan": "pro"})
        self.assertEqual(r.status_code, 200, r.text); self.assertEqual((r.json()["plan"], r.json()["checkout"]), ("pro", True))
        en, ver, cli, plan = self.sql("SELECT terminos_aceptados_en, terminos_version, terminos_cliente_en, plan FROM usuarios WHERE email=?",
                                      ("ana@gmail.com",))[0]
        self.assertTrue(en.startswith("20") and not en.startswith("1999")); self.assertEqual((ver, cli), (config.TERMINOS_VERSION, "1999-01-01T00:00:00Z"))
        self.assertIn(plan or "free", ("free",))   # nunca Pro sin Stripe

    def test_register_plan_whitelist(self):
        r = self.c.post("/v1/auth/register", json={"name": "B", "email": "b@gmail.com", "password": PW, "acepta_terminos": True, "nif": _nif_de("b@gmail.com"), "plan": "premium"})
        self.assertEqual((r.json()["plan"], r.json()["checkout"]), ("free", False))

    def _google(self, params, email="nuevo@gmail.com"):
        r = self.c.get("/v1/auth/google/start", params=params, follow_redirects=False)
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
        claims = {"iss": "https://accounts.google.com", "aud": "cid.apps.googleusercontent.com", "exp": time.time() + 600, "nonce": q["nonce"],
                  "sub": "888", "email": email, "email_verified": True, "name": "N"}
        with mock.patch.object(requests, "post", return_value=mock.Mock(status_code=200, json=lambda: {"id_token": jwt(**claims)})):
            return self.c.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)

    def test_google_new_account_needs_terms(self):
        r = self._google({})
        self.assertIn("error=terms_required", r.headers["location"]); self.assertNotIn("set-cookie", r.headers)
        self.assertIsNone(auth.usuario_por_email("nuevo@gmail.com", db=self.path))
        r = self._google({"acepta_terminos": "true", "plan": "founder"})
        self.assertEqual(r.headers["location"], f"{APP}/?checkout=founder"); self.assertIn("cq_api=", r.headers["set-cookie"])
        en, ver = self.sql("SELECT terminos_aceptados_en, terminos_version FROM usuarios WHERE email=?", ("nuevo@gmail.com",))[0]
        self.assertTrue(en); self.assertEqual(ver, config.TERMINOS_VERSION)

    def test_google_existing_user_needs_no_terms(self):
        self.assertEqual(self._google({"acepta_terminos": "true"}).status_code, 302)
        self.c.cookies.clear()
        r = self._google({})
        self.assertEqual(r.headers["location"], f"{APP}/"); self.assertIn("cq_api=", r.headers["set-cookie"])


class Plan(Base):
    def test_founder_offer_checkout_and_portal(self):
        with mock.patch.object(billing, "plazas_restantes", return_value=97) as pr:   # el recuento en sí: test_billing
            r = self.c.get("/v1/public/founder-offer")
        self.assertEqual(r.json(), {"taken": 3, "total": 100}); self.assertIn("max-age=60", r.headers["cache-control"])
        pr.assert_called_once_with(db=self.path)
        self.alta(nif=None)
        self.assertEqual(self.c.post("/v1/billing/checkout", json={"plan": "pro", "period": "semana"}).status_code, 400)
        self.assertEqual(self.c.post("/v1/billing/checkout", json={"plan": "pro", "period": "mes"}).json()["error"]["code"], "payments_unavailable")
        self.assertEqual(self.c.post("/v1/billing/portal").json()["error"]["code"], "no_subscription")
        with mock.patch("core.billing.crear_checkout", return_value="https://checkout.stripe.com/x") as cc:
            self.assertEqual(self.c.post("/v1/billing/checkout", json={"plan": "pro", "period": "año"}).json(), {"url": "https://checkout.stripe.com/x"})
        self.assertEqual(cc.call_args.args[1], "year")


class Pendiente(Base):
    def test_plan_survives_login_until_dismissed(self):
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": True, "nif": _nif_de("ana@gmail.com"),
                                                   "plan": "founder", "period": "año"})
        self.assertEqual(r.json()["checkout_pendiente"], {"plan": "founder", "period": "año"})
        self.assertEqual(self.c.get("/v1/me").json()["checkout_pendiente"], {"plan": "founder", "period": "año"})
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com")   # otro dispositivo
        r = otro.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.assertEqual(r.json()["checkout_pendiente"], {"plan": "founder", "period": "año"})
        self.assertEqual(self.sql("SELECT plan FROM usuarios WHERE email='ana@gmail.com'")[0][0] or "free", "free")   # nunca Pro
        self.assertEqual(otro.post("/v1/billing/checkout-pendiente/descartar").json(), {"ok": True, "checkout_pendiente": None})
        self.assertIsNone(self.c.get("/v1/me").json()["checkout_pendiente"])
        self.assertEqual(TestClient(self.c.app, base_url="https://api.cuadrano.com").post("/v1/billing/checkout-pendiente/descartar").status_code, 401)

    def test_bad_period_defaults_to_month_and_webhook_clears(self):
        self.c.post("/v1/auth/register", json={"name": "B", "email": "b@gmail.com", "password": PW, "acepta_terminos": True, "nif": _nif_de("b@gmail.com"), "plan": "pro", "period": "semana"})
        u = auth.usuario_por_email("b@gmail.com", db=self.path)
        self.assertEqual(auth.checkout_pendiente(u["id"], db=self.path), {"plan": "pro", "period": "mes"})
        c = billing._con(self.path)
        try: billing._upsert(c, "sub_1", u["id"], "cus_1", "price_x", "pro", "active")
        finally: c.close()
        self.assertIsNone(self.sql("SELECT plan_pendiente FROM usuarios WHERE id=?", (u["id"],))[0][0])

    def test_precios(self):
        self.assertEqual(self.c.get("/v1/billing/precios").status_code, 401)
        self.alta(nif=None)
        with mock.patch.object(billing, "plazas_restantes", return_value=40):
            self.assertEqual(self.c.get("/v1/billing/precios").json(), {"mes": 9, "año": 90, "fundador": True, "plazas_restantes": 40,
                                                                    "normal_mes": 12, "normal_año": 120})
        with mock.patch.object(billing, "plazas_restantes", return_value=0):
            self.assertEqual(self.c.get("/v1/billing/precios").json(), {"mes": 12, "año": 120, "fundador": False, "plazas_restantes": 0,
                                                                    "normal_mes": 12, "normal_año": 120})


class Demo(Base):
    def test_demo_is_read_only(self):
        u = self.alta(nif=None)
        self.sql("UPDATE clientes SET nif='00000000T' WHERE id=?", (u["cliente_id"],))
        self.assertEqual(self.c.get("/v1/me").status_code, 200)
        for m, p, b in (("PATCH", "/v1/me", {"name": "x"}), ("POST", "/v1/sources/telegram/link", None), ("POST", "/v1/taxes/303/filed", {"year": 2026, "q": 3, "filed": True})):
            r = self.c.request(m, p, json=b)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "demo"), p)


if __name__ == "__main__":
    unittest.main()
