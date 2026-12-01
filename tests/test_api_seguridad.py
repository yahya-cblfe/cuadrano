"""Seguridad de la API v1 recorriendo TODAS las rutas de api.main.RUTAS (una ruta nueva entra sola en estas pruebas):
sin sesión -> 401 salvo la lista pública; escrituras con un Origin ajeno -> 403; la demo no escribe; otra cuenta nunca llega
a una factura ajena (ni leer, ni cambiar, ni cobrar); sesiones (token falso, caducado, cerrado, guardado con hash); subidas
(nombres con rutas, extensiones disfrazadas, demasiados archivos); el original se sirve sin ejecutar nada; los 500 no
filtran datos; el enlace del gestor revocado deja de ir; y el login no dice si un correo existe. BD temporal, datos sintéticos."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from starlette.testclient import TestClient
from core import auth, storage
from test_api import APP, PW, Base, _nif_de
from api.main import RUTAS

# Rutas que se usan sin sesión (alta, login, enlace del gestor, oferta y aviso de plazo). Si se añade otra, va aquí a propósito.
PUBLICAS = {"/auth/register", "/auth/login", "/auth/logout", "/auth/email/verify", "/auth/email/resend", "/auth/password/forgot",
            "/auth/password/reset", "/auth/google/start", "/auth/google/callback", "/gestor/{token}", "/gestor/{token}/libro",
            "/gestor/{token}/zip", "/public/founder-offer", "/recordatorio-plazo", "/recordatorio-plazo/confirmar", "/recordatorio-plazo/baja"}
# Escrituras que la demo sí puede hacer (ninguna fuera de las públicas).
DEMO_PUEDE: set = set()
ESCRIBE = ("POST", "PATCH", "PUT", "DELETE")


def rutas(metodos=None):
    """(método, plantilla, ruta concreta) de cada ruta de la API."""
    for r in RUTAS:
        for m in sorted(r.methods - {"HEAD"}):
            if metodos and m not in metodos: continue
            yield m, r.path, r.path


def concreta(path: str, fid: int = 1) -> str:
    return "/v1" + (path.replace("{id}", str(fid)).replace("{token}", "x" * 32).replace("{job}", "j")
                    .replace("{key}", "k").replace("{model}", "303"))


def cliente(app):
    return TestClient(app, base_url="https://api.cuadrano.com")


class SinSesion(Base):
    def test_toda_ruta_privada_pide_sesion(self):
        vistas = set()
        for m, plantilla, _ in rutas():
            vistas.add(plantilla)
            r = self.c.request(m, concreta(plantilla), json={} if m in ESCRIBE else None)
            self.assertNotEqual(r.status_code, 500, f"{m} {plantilla}: {r.text[:200]}")
            if plantilla in PUBLICAS: continue
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "unauthenticated"), f"{m} {plantilla}")
        self.assertEqual(PUBLICAS - vistas, set(), "una ruta pública de la lista ya no existe: quítala de PUBLICAS")

    def test_cookie_falsa_larga_o_caducada(self):
        self.alta()
        bueno = self.c.cookies.get("cq_api")
        for token in ("x" * 43, "", "A" * 5000, bueno + "x", "' OR 1=1 --"):
            otro = cliente(self.c.app); otro.cookies.set("cq_api", token, domain="api.cuadrano.com")
            self.assertEqual(otro.get("/v1/me").status_code, 401, token[:20])
        self.sql("UPDATE sesiones SET caduca=?", (time.time() - 1,))   # caducada en la BD
        self.assertEqual(self.c.get("/v1/me").status_code, 401)

    def test_salir_invalida_el_token_en_el_servidor(self):
        self.alta()
        token = self.c.cookies.get("cq_api")
        self.assertEqual(self.c.post("/v1/auth/logout").status_code, 204)
        robado = cliente(self.c.app); robado.cookies.set("cq_api", token, domain="api.cuadrano.com")   # alguien que copió la cookie antes
        self.assertEqual(robado.get("/v1/me").status_code, 401)

    def test_el_token_solo_se_guarda_con_hash(self):
        self.alta()
        token = self.c.cookies.get("cq_api")
        guardado = [str(v) for fila in self.sql("SELECT * FROM sesiones") for v in fila]
        self.assertTrue(guardado)
        self.assertNotIn(token, guardado)

    def test_cambiar_la_contraseña_cierra_las_demas_sesiones(self):
        self.alta()
        movil = cliente(self.c.app)
        self.assertEqual(movil.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW}).status_code, 200)
        with mock.patch("core.mailer.enviar") as env:
            self.c.post("/v1/auth/password/forgot", json={"email": "ana@gmail.com"})
        tok = env.call_args.args[2].split("token=")[1].split()[0]
        self.assertEqual(self.c.post("/v1/auth/password/reset", json={"token": tok, "password": "otraClave2026!"}).status_code, 200)
        self.assertEqual(movil.get("/v1/me").status_code, 401)


class Csrf(Base):
    def test_toda_escritura_rechaza_un_origen_ajeno(self):
        u = self.alta(); fid = self.factura(u["cliente_id"])
        for origen in ("https://evil.example", "https://app.cuadrano.com.evil.example", "null", "http://app.cuadrano.com"):
            for m, plantilla, _ in rutas(ESCRIBE):
                r = self.c.request(m, concreta(plantilla, fid), json={}, headers={"Origin": origen})
                self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "forbidden_origin"), f"{origen} {m} {plantilla}")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM facturas WHERE rowid=?", (fid,))[0][0], 1)   # nada se borró
        self.assertEqual(self.c.get("/v1/me").status_code, 200)   # y la sesión sigue

    def test_cors_no_da_credenciales_a_otra_web(self):
        for origen in ("https://evil.example", "https://app.cuadrano.com.evil.example"):
            r = self.c.get("/v1/me", headers={"Origin": origen})
            self.assertNotEqual(r.headers.get("access-control-allow-origin"), origen)


class Demo(Base):
    def test_la_demo_no_escribe_en_ninguna_ruta(self):
        u = self.alta(nif=None); self.sql("UPDATE clientes SET nif='00000000T' WHERE id=?", (u["cliente_id"],))
        fid = self.factura(u["cliente_id"])
        antes = self.sql("SELECT * FROM facturas")
        for m, plantilla, _ in rutas(ESCRIBE):
            if plantilla in PUBLICAS or plantilla in DEMO_PUEDE: continue
            r = self.c.request(m, concreta(plantilla, fid), json={})
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "demo"), f"{m} {plantilla}")
        self.assertEqual(self.sql("SELECT * FROM facturas"), antes)


class OtraCuenta(Base):
    """Bea (Pro, con NIF) intenta todo sobre las facturas de Ana con cuerpos válidos: siempre 404 y nada cambia."""
    def setUp(self):
        super().setUp()
        self.ana = self.alta("ana@gmail.com", nif="12345678Z")
        self.gasto = self.factura(self.ana["cliente_id"], emisor_nombre="Proveedor Secreto S.L.")
        self.ingreso = self.factura(self.ana["cliente_id"], tipo="ingreso", receptor_nombre="Cliente Secreto S.L.", receptor_nif="B87654321",
                                    emisor_nif="12345678Z", revisada=1)
        storage.guardar(f"sync/{self.ana['cliente_id']}/upload_abcd1234_f.pdf", b"%PDF-1.4 secreto")
        self.bea_c = cliente(self.c.app)
        self.bea = self.alta("bea@gmail.com", nif=_nif_de("bea@gmail.com"), cliente=self.bea_c)
        self.sql("UPDATE usuarios SET plan='pro' WHERE id=?", (self.bea["id"],))

    def test_ninguna_ruta_con_id_llega_a_una_factura_ajena(self):
        cuerpo = {"total": 1, "base": 1, "kind": "gasto", "issuer": "Hackeado", "level": "no", "paid": True}
        antes = self.sql("SELECT * FROM facturas ORDER BY rowid")
        for fid in (self.gasto, self.ingreso):
            for m, plantilla, _ in rutas():
                if "{id}" not in plantilla or plantilla.startswith(("/sources", "/rules", "/undetected")): continue
                r = self.bea_c.request(m, concreta(plantilla, fid), json=cuerpo if m in ESCRIBE else None)
                self.assertEqual(r.status_code, 404, f"{m} {plantilla}: {r.text[:200]}")
                self.assertNotIn(b"Secreto", r.content); self.assertNotIn(b"%PDF", r.content)
        self.assertEqual(self.sql("SELECT * FROM facturas ORDER BY rowid"), antes)

    def test_borrado_en_lote_ignora_ids_ajenos(self):
        r = self.bea_c.post("/v1/invoices/delete", json={"ids": [self.gasto, self.ingreso, -1, "1 OR 1=1"]})
        self.assertEqual(r.json().get("deleted", 0), 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM facturas"), [(2,)])

    def test_listas_busqueda_y_exportes_solo_lo_propio(self):
        for p in ("/v1/invoices", "/v1/invoices?q=Secreto", "/v1/invoices?q=%27%20OR%201%3D1%20--", "/v1/invoices?status=todas",
                  "/v1/summary", "/v1/exports?format=csv&year=2026&q=3",
                  "/v1/me/export", "/v1/me/gestor/zip?year=2026&q=3", "/v1/undetected", "/v1/taxes?year=2026&q=3"):
            r = self.bea_c.get(p)
            self.assertNotEqual(r.status_code, 500, p)
            self.assertNotIn(b"Secreto", r.content, p)
        self.assertEqual(self.bea_c.get("/v1/invoices").json()["items"], [])

    def test_admin_solo_para_admin(self):
        for m, plantilla, _ in rutas():
            if not plantilla.startswith("/admin"): continue
            self.assertEqual(self.bea_c.request(m, concreta(plantilla), json={} if m in ESCRIBE else None).status_code, 403, plantilla)
        with mock.patch.dict(os.environ, {"ADMIN_EMAILS": "ADMIN@x.com, otro@x.com"}):   # parecerse no basta
            self.assertEqual(self.bea_c.get("/v1/admin/ia-coste").status_code, 403)


class Subidas(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta()
        self.vistos = []

    def _ingest(self, cid, path, origen="upload", con=None):
        self.vistos.append(Path(path))
        return {"estado": "ok", "factura_id": self.factura(cid, archivo=f"upload_00000000_{Path(path).name}"), "duplicado": False, "motivo": None}

    def subir(self, *ficheros, **kw):
        with mock.patch("core.pipeline.ingest_file", side_effect=self._ingest):
            return self.c.post("/v1/invoices/upload", files=[("files", f) for f in ficheros], **kw)

    def test_nombres_con_rutas_no_salen_de_la_carpeta_temporal(self):
        r = self.subir(("../../../../etc/cron.d/x.pdf", b"%PDF-1.4", "application/pdf"),
                       ("..\\..\\windows\\x.jpg", b"\xff\xd8\xff", "image/jpeg"), ("/abs/ruta.png", b"\x89PNG", "image/png"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([p.name for p in self.vistos], ["x.pdf", "x.jpg", "ruta.png"])
        tmp = Path(tempfile.gettempdir()).resolve()
        for p in self.vistos:
            self.assertNotIn("..", p.parts)
            self.assertEqual(p.resolve().parent.parent, tmp)   # <tmp>/<carpeta nueva>/<nombre>, nunca fuera
            self.assertFalse(p.exists())   # el temporal se borra al acabar

    def test_extensiones_disfrazadas_vacios_y_ocultos_se_saltan(self):
        r = self.subir(("factura.pdf.exe", b"MZ", "application/pdf"), ("factura.html", b"<script>", "text/html"),
                       ("dibujo.svg", b"<svg onload=alert(1)>", "image/svg+xml"), ("vacia.pdf", b"", "application/pdf"),
                       (".pdf", b"%PDF", "application/pdf"))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.vistos, [])
        self.assertEqual(len(r.json()["skipped"]), 5)

    def test_demasiado_grande(self):
        with mock.patch("core.subidas.MAX_BYTES", 10):
            r = self.subir(("grande.pdf", b"%PDF" + b"x" * 20, "application/pdf"))
        self.assertEqual((self.vistos, len(r.json()["skipped"])), ([], 1))
        with mock.patch("core.subidas.MAX_LOTE_BYTES", 10):
            self.assertEqual(self.subir(("a.pdf", b"%PDF" + b"x" * 20, "application/pdf")).json()["error"]["code"], "batch_too_large")

    def test_demasiados_archivos_es_un_413_claro_no_un_500(self):
        r = self.subir(*[(f"f{i}.pdf", b"%PDF", "application/pdf") for i in range(61)])
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (413, "too_many_files"))
        r = self.subir(("f.pdf", b"%PDF", "application/pdf"), data={f"x{i}": "1" for i in range(12)})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.vistos, [])

    def test_cuerpos_json_malos(self):
        self.assertEqual(self.c.patch("/v1/me", content=b'{"name":"' + b"a" * 1_100_000 + b'"}').status_code, 413)
        for raw in (b"{nope", b"[1,2]", b'"texto"', b"\xff\xfe"):
            self.assertEqual(self.c.patch("/v1/me", content=raw).json()["error"]["code"], "invalid_json", raw)


class Original(Base):
    """GET /invoices/{id}/file nunca deja que el navegador ejecute lo que llegó por correo o Telegram."""
    def setUp(self):
        super().setUp()
        self.cid = self.alta()["cliente_id"]

    def servir(self, archivo, datos):
        fid = self.factura(self.cid, archivo=archivo)
        storage.guardar(f"sync/{self.cid}/{archivo}", datos)
        return self.c.get(f"/v1/invoices/{fid}/file")

    def test_html_y_svg_van_en_sandbox(self):
        for archivo, datos in (("mail_abcd1234_x.html", b"<script>alert(1)</script>"), ("mail_abcd1234_x.svg", b"<svg onload=alert(1)/>")):
            r = self.servir(archivo, datos)
            self.assertEqual(r.headers["content-security-policy"], "sandbox", archivo)
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            if archivo.endswith(".html"): self.assertTrue(r.headers["content-disposition"].startswith("attachment"))

    def test_nombre_no_rompe_la_cabecera(self):
        r = self.servir('mail_abcd1234_a"b\r\nSet-Cookie: x=1.pdf', b"%PDF")
        self.assertFalse(any("x=1" in v for v in r.headers.get_list("set-cookie")))
        self.assertNotIn("\n", r.headers["content-disposition"]); self.assertEqual(r.headers["content-disposition"].count('"'), 2)
        self.assertTrue(r.headers["cache-control"].startswith("private"))

    def test_id_raro(self):
        for fid in ("abc", "1;DROP TABLE facturas", "-1", "99999999999999999999999", "-99999999999999999999999"):
            self.assertEqual(self.c.get(f"/v1/invoices/{fid}/file").status_code, 404, fid)
        for m, plantilla, _ in rutas():   # en todas las rutas con {id}: un id enorme es 404, nunca un 500
            if "{id}" in plantilla:
                r = self.c.request(m, concreta(plantilla, "99999999999999999999999"), json={"level": "no", "paid": True} if m in ESCRIBE else None)
                self.assertEqual(r.status_code, 404, f"{m} {plantilla}")
        self.assertTrue(self.sql("SELECT name FROM sqlite_master WHERE name='facturas'"))


class Errores(Base):
    def test_un_500_no_filtra_nada(self):
        self.alta()
        secreto = "postgres://user:clave@db/neon DATABASE_URL"
        with mock.patch("core.consultas.pagina", side_effect=RuntimeError(secreto)), self.assertLogs("api", "ERROR") as logs:
            r = self.c.get("/v1/invoices")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (500, "internal"))
        self.assertNotIn("clave", r.text); self.assertNotIn("Traceback", r.text)
        self.assertNotIn("clave", "\n".join(logs.output))   # al log solo va el tipo de excepción


class Gestor(Base):
    def test_enlace_revocado_y_tokens_inventados(self):
        u = self.alta()
        token = self.c.post("/v1/me/gestor").json()["url"].split("?t=")[1]
        self.assertGreaterEqual(len(token), 32)   # 24 bytes al azar
        self.assertEqual(self.c.get(f"/v1/gestor/{token}").status_code, 200)
        for malo in (token[:-1], token.upper() if token.upper() != token else token.lower(), "%27%20OR%201%3D1--", "x" * 200):
            self.assertEqual(self.c.get(f"/v1/gestor/{malo}").status_code, 404, malo)
        self.assertEqual(self.c.delete("/v1/me/gestor").status_code, 204)
        for p in ("", "/zip", "/libro?book=emitidas"):
            self.assertEqual(self.c.get(f"/v1/gestor/{token}{p}").status_code, 404, p)

    def test_el_gestor_no_puede_escribir(self):
        self.alta()
        token = self.c.post("/v1/me/gestor").json()["url"].split("?t=")[1]
        for m in ESCRIBE:
            self.assertIn(self.c.request(m, f"/v1/gestor/{token}", json={}).status_code, (404, 405), m)


class LoginCsrfGoogle(Base):
    """«Entrar con Google» por la API: la vuelta (?code=&state=) solo vale en el navegador que empezó (cookie cq_oauth).
    Si no, un atacante empieza el login con SU Google y manda el enlace de vuelta a la víctima, que quedaría dentro de la
    cuenta del atacante (y subiría allí sus facturas)."""
    def empezar(self, cliente):
        import json as _j, requests as _r
        from urllib.parse import parse_qs, urlsplit
        from test_api import jwt
        r = cliente.get("/v1/auth/google/start", params={"acepta_terminos": "true"}, follow_redirects=False)
        q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
        claims = {"iss": "https://accounts.google.com", "aud": "cid.apps.googleusercontent.com", "exp": time.time() + 600, "nonce": q["nonce"],
                  "sub": "666", "email": "atacante@gmail.com", "email_verified": True, "name": "Atacante"}
        return r, q, mock.patch.object(_r, "post", return_value=mock.Mock(status_code=200, json=lambda: {"id_token": jwt(**claims)}))

    def test_la_cookie_del_navegador_es_httponly_y_solo_de_la_api(self):
        r, _, _ = self.empezar(self.c)
        ck = [v.lower() for v in r.headers.get_list("set-cookie") if v.startswith("cq_oauth=")][0]
        for x in ("httponly", "secure", "samesite=lax", "path=/v1"): self.assertIn(x, ck)
        self.assertNotIn("domain=", ck)   # solo api.cuadrano.com

    def test_el_enlace_de_vuelta_no_vale_en_otro_navegador(self):
        _, q, google = self.empezar(self.c)   # el atacante
        victima = cliente(self.c.app)
        with google:
            r = victima.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/entrar?error=google_login", r.headers["location"])
        self.assertFalse(any(v.startswith("cq_api=") for v in r.headers.get_list("set-cookie")))
        self.assertEqual(victima.get("/v1/me").status_code, 401)
        self.assertIsNone(auth.usuario_por_email("atacante@gmail.com", db=self.path))   # ni se crea la cuenta
        with google:   # y el state ya no sirve ni al atacante (un solo uso)
            self.assertIn("error=", self.c.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False).headers["location"])

    def test_cookie_de_otro_navegador_tampoco(self):
        _, q, google = self.empezar(self.c)
        otro = cliente(self.c.app); otro.cookies.set("cq_oauth", "x" * 32, domain="api.cuadrano.com", path="/v1")
        with google:
            r = otro.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
        self.assertIn("error=google_login", r.headers["location"])

    def test_el_mismo_navegador_si_entra(self):
        _, q, google = self.empezar(self.c)
        with google:
            r = self.c.get("/v1/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
        self.assertTrue(any(v.startswith("cq_api=") for v in r.headers.get_list("set-cookie")), r.headers.get("location"))


class Login(Base):
    def test_no_dice_si_un_correo_existe(self):
        self.alta()
        self.c.cookies.clear()
        a = self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": "malmalmal1"})
        b = self.c.post("/v1/auth/login", json={"email": "nadie@gmail.com", "password": "malmalmal1"})
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))

    def test_bloqueo_tambien_para_correos_que_no_existen(self):
        for _ in range(6): r = self.c.post("/v1/auth/login", json={"email": "nadie@gmail.com", "password": "mal"})
        self.assertEqual(r.status_code, 429)   # si no, se notaría qué correos existen

    def test_volver_de_google_nunca_lleva_a_otra_web(self):
        from api.cuenta import _a_la_app, _siguiente
        for n in ("//evil.com", "/\\evil.com", "https://evil.com", "javascript:alert(1)", "evil.com", None, ""):
            self.assertTrue(_a_la_app(_siguiente(n)).startswith(APP + "/"), n)

    def test_la_contraseña_no_se_guarda_en_claro(self):
        self.alta()
        for fila in self.sql("SELECT * FROM usuarios"):
            self.assertNotIn(PW, [str(v) for v in fila])


if __name__ == "__main__":
    unittest.main()
