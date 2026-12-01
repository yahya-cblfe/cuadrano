"""Funciones de la API v1 de principio a fin, como las usa la app (BD temporal, IA y Stripe simulados, datos sintéticos):
- Recorrido completo: alta -> confirmar el correo -> foto de una factura (cámara del móvil) -> revisar y confirmar ->
  resumen e impuestos -> exportar -> enlace del gestor -> mis datos -> borrar la cuenta.
- Las rutas que ningún otro test tocaba: /auth/email/verify y /resend, /me/export, /billing/cancel, /reactivate, /change-plan.
- Fotos: los formatos que manda la cámara de un móvil (JPEG, HEIC, WebP, PNG) se aceptan con cualquier nombre."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import io, json, os, sys, unittest, zipfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import auth, storage
from test_api import APP, PW, Base, _nif_de

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64   # cabecera de una foto (el pipeline va simulado)


class Correo(Base):
    """Con envío de correo (RESEND_API_KEY) hay que confirmar el correo con un código de 6 cifras antes de entrar."""
    def setUp(self):
        super().setUp()
        self.mails = []
        self.p = [mock.patch.dict(os.environ, {"RESEND_API_KEY": "re_test"}),
                  mock.patch("core.mailer.enviar", side_effect=lambda to, subj, body: self.mails.append((to, subj, body)) or True)]
        for p in self.p: p.start()

    def tearDown(self):
        for p in reversed(self.p): p.stop()
        super().tearDown()

    def codigo(self) -> str:
        return self.mails[-1][1][:6]

    def registrar(self):
        r = self.c.post("/v1/auth/register", json={"name": "Ana", "email": "ana@gmail.com", "password": PW, "acepta_terminos": True,
                                                   "nif": _nif_de("ana@gmail.com")})
        self.c.cookies.clear()
        return r

    def test_sin_confirmar_no_entra_y_con_el_codigo_si(self):
        self.registrar()
        r = self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "email_unverified"))
        self.assertNotIn("set-cookie", r.headers)
        self.assertEqual(self.mails[-1][0], "ana@gmail.com")
        cod = self.codigo()
        malo = "000000" if cod != "000000" else "111111"
        self.assertEqual(self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": malo}).json()["error"]["code"], "invalid_code")
        r = self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": cod})
        self.assertEqual(r.status_code, 200, r.text); self.assertTrue(r.json()["ok"])
        self.assertEqual(self.c.get("/v1/me").json()["email"], "ana@gmail.com")   # el código ya abre la sesión
        self.assertEqual(self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": cod}).status_code, 400)   # un solo uso

    def test_reenviar_cambia_el_codigo_y_no_dice_si_existe(self):
        self.registrar()
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        viejo, n = self.codigo(), len(self.mails)
        self.assertEqual(self.c.post("/v1/auth/email/resend", json={"email": "ana@gmail.com"}).json(), {"ok": True})
        self.assertEqual(len(self.mails), n + 1)
        self.assertEqual(self.c.post("/v1/auth/email/resend", json={"email": "nadie@gmail.com"}).json(), {"ok": True})   # misma respuesta
        self.assertEqual(len(self.mails), n + 1)   # pero a nadie se le manda nada
        if viejo != self.codigo():
            self.assertEqual(self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": viejo}).status_code, 400)
        self.assertEqual(self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": self.codigo()}).status_code, 200)

    def test_codigo_para_un_correo_que_no_existe(self):
        r = self.c.post("/v1/auth/email/verify", json={"email": "nadie@gmail.com", "code": "123456"})
        self.assertEqual(r.json()["error"]["code"], "invalid_code")

    def test_demasiados_intentos_caduca_el_codigo(self):
        self.registrar(); self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        cod = self.codigo()
        for _ in range(auth.CODIGO_INTENTOS):
            self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": "999999" if cod != "999999" else "888888"})
        self.assertEqual(self.c.post("/v1/auth/email/verify", json={"email": "ana@gmail.com", "code": cod}).status_code, 400)


class MisDatos(Base):
    def test_exportar_todo_trae_lo_mio_y_nada_mas(self):
        ana = self.alta(); cid = ana["cliente_id"]
        self.factura(cid, emisor_nombre="Viveros Martín S.L."); self.factura(cid, emisor_nombre="=CMD()")
        storage.guardar(f"sync/{cid}/upload_abcd1234_f.pdf", b"%PDF-1.4 mio")
        otra = self.alta("bea@gmail.com", nif=_nif_de("bea@gmail.com"), cliente=type(self.c)(self.c.app, base_url="https://api.cuadrano.com"))
        self.factura(otra["cliente_id"], emisor_nombre="Ajeno S.A.")
        storage.guardar(f"sync/{otra['cliente_id']}/upload_ffff0000_x.pdf", b"%PDF ajeno")
        r = self.c.get("/v1/me/export")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "application/zip"))
        self.assertIn("attachment", r.headers["content-disposition"])
        z = zipfile.ZipFile(io.BytesIO(r.content))
        nombres = z.namelist()
        for f in ("cuenta.json", "facturas.csv", "cambios.csv", "LEEME.txt"): self.assertIn(f, nombres)
        self.assertEqual(json.loads(z.read("cuenta.json"))["correo"], "ana@gmail.com")
        csv_ = z.read("facturas.csv").decode("utf-8-sig")
        self.assertIn("Viveros Martín", csv_); self.assertNotIn("Ajeno", csv_)
        self.assertIn("'=CMD()", csv_)   # sin fórmulas al abrirlo en Excel
        originales = [z.read(n) for n in nombres if n.startswith("archivos/")]
        self.assertEqual(originales, [b"%PDF-1.4 mio"])


class Suscripcion(Base):
    """Cancelar, reactivar y cambiar de mensual a anual (Stripe simulado en core.billing)."""
    def setUp(self):
        super().setUp()
        self.alta()

    def test_cancelar(self):
        with mock.patch("core.billing.cancelar", return_value="2026-12-01T00:00:00Z") as f:
            self.assertEqual(self.c.post("/v1/billing/cancel").json(), {"ok": True, "endsAt": "2026-12-01T00:00:00Z"})
        self.assertEqual(f.call_args.args[0], auth.usuario_por_email("ana@gmail.com", db=self.path)["id"])
        with mock.patch("core.billing.cancelar", return_value=""):
            self.assertEqual(self.c.post("/v1/billing/cancel").json(), {"ok": True, "endsAt": None})
        with mock.patch("core.billing.cancelar", return_value=None):
            self.assertEqual(self.c.post("/v1/billing/cancel").json()["error"]["code"], "no_subscription")

    def test_reactivar(self):
        with mock.patch("core.billing.reactivar", return_value="2027-01-01T00:00:00Z"):
            self.assertEqual(self.c.post("/v1/billing/reactivate").json(), {"ok": True, "renewsAt": "2027-01-01T00:00:00Z"})
        with mock.patch("core.billing.reactivar", return_value=None):
            r = self.c.post("/v1/billing/reactivate")
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "no_subscription"))
            self.assertIn("Pasar a Pro", r.json()["error"]["message_es"])

    def test_cambiar_de_periodo(self):
        self.assertEqual(self.c.post("/v1/billing/change-plan", json={"period": "semana"}).json()["error"]["code"], "invalid_period")
        self.assertEqual(self.c.post("/v1/billing/change-plan", json={}).status_code, 400)
        with mock.patch("core.billing.cambiar_periodo", return_value=True) as f:
            self.assertEqual(self.c.post("/v1/billing/change-plan", json={"period": "year"}).json(), {"ok": True})
        self.assertEqual(f.call_args.args[1], "year")
        with mock.patch("core.billing.cambiar_periodo", return_value=False):
            self.assertEqual(self.c.post("/v1/billing/change-plan", json={"period": "month"}).status_code, 409)

    def test_stripe_caido_es_un_503_claro(self):
        for ruta, fn, cuerpo in (("cancel", "cancelar", None), ("reactivate", "reactivar", None), ("change-plan", "cambiar_periodo", {"period": "year"})):
            with mock.patch(f"core.billing.{fn}", side_effect=RuntimeError("sin clave")):
                r = self.c.post(f"/v1/billing/{ruta}", json=cuerpo)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "payments_unavailable"), ruta)
            self.assertNotIn("sin clave", r.text)

    def test_sin_sesion_y_desde_otra_web(self):
        for ruta in ("cancel", "reactivate", "change-plan"):
            self.assertEqual(self.c.post(f"/v1/billing/{ruta}", json={"period": "year"}, headers={"Origin": "https://evil.example"}).status_code, 403)
        self.c.cookies.clear()
        for ruta in ("cancel", "reactivate", "change-plan"):
            self.assertEqual(self.c.post(f"/v1/billing/{ruta}", json={"period": "year"}).status_code, 401)


class Fotos(Base):
    """Lo que manda la cámara del móvil: JPEG casi siempre (iPhone convierte HEIC al hacer la foto desde la web),
    a veces HEIC, WebP o PNG, con nombres como image.jpg, IMG_0001.HEIC o foto-20261105-1203.jpg."""
    def setUp(self):
        super().setUp()
        self.cid = self.alta()["cliente_id"]
        self.vistos = []

    def _ingest(self, cid, path, origen="upload", con=None):
        self.vistos.append(Path(path).name)
        return {"estado": "ok", "factura_id": self.factura(cid, archivo=f"upload_00000000_{Path(path).name}", revisada=0, confianza=0.6,
                                                           motivo="Lectura dudosa", fecha="2026-08-20"), "duplicado": False, "motivo": None}

    def test_formatos_de_la_camara(self):
        fotos = [("image.jpg", JPEG, "image/jpeg"), ("IMG_0001.HEIC", b"\x00\x00\x00\x18ftypheic", "image/heic"),
                 ("foto-20261105-1203.jpeg", JPEG, "image/jpeg"), ("captura.webp", b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
                 ("scan.PNG", b"\x89PNG\r\n\x1a\n", "image/png")]
        with mock.patch("core.pipeline.ingest_file", side_effect=self._ingest):
            r = self.c.post("/v1/invoices/upload", files=[("files", f) for f in fotos])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["skipped"], [])
        self.assertEqual(self.vistos, [f[0] for f in fotos])
        self.assertEqual({i["status"] for i in r.json()["items"]}, {"por_revisar"})   # una foto se revisa antes de contar

    def test_la_foto_se_ve_en_linea(self):
        with mock.patch("core.pipeline.ingest_file", side_effect=self._ingest):
            fid = self.c.post("/v1/invoices/upload", files=[("files", ("image.jpg", JPEG, "image/jpeg"))]).json()["items"][0]["id"]
        storage.guardar(f"sync/{self.cid}/upload_00000000_image.jpg", JPEG)
        r = self.c.get(f"/v1/invoices/{fid}/file")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "image/jpeg"))
        self.assertTrue(r.headers["content-disposition"].startswith("inline"))
        self.assertEqual(r.content, JPEG)


class Recorrido(Base):
    """Un autónomo de principio a fin, solo con la API (como la app)."""
    def test_de_la_foto_al_gestor(self):
        # 1) alta con NIF -> sesión y prueba de Pro
        ana = self.alta("ana@gmail.com", nif="12345678Z"); cid = ana["cliente_id"]
        me = self.c.get("/v1/me").json()
        self.assertEqual((me["email"], me["needsNif"]), ("ana@gmail.com", False))
        vacio = self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()
        self.assertEqual((vacio["invoiceCount"], vacio["setAside"]), (0, 0.0))

        # 2) foto de un ticket de gasto con la cámara; la IA lo lee con dudas
        def ingest(cid_, path, origen="upload", con=None):
            rid = self.factura(cid_, archivo=f"upload_00000000_{Path(path).name}", tipo="gasto", emisor_nombre="Ferretería López",
                               emisor_nif="B11111111", base=200.0, iva=42.0, total=240.0, cuadra=0, revisada=0, confianza=0.6,
                               motivo="Lectura dudosa", fecha="2026-08-20", trimestre=3)
            return {"estado": "ok", "factura_id": rid, "duplicado": False, "motivo": None}
        with mock.patch("core.pipeline.ingest_file", side_effect=ingest):
            r = self.c.post("/v1/invoices/upload", files=[("files", ("foto-20260820.jpg", JPEG, "image/jpeg"))])
        self.assertEqual(r.status_code, 200, r.text)
        gasto = r.json()["items"][0]
        self.assertEqual((gasto["status"], gasto["issuer"]), ("por_revisar", "Ferretería López"))
        self.assertEqual(self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()["toReview"], 1)
        self.assertEqual([i["id"] for i in self.c.get("/v1/invoices", params={"status": "por_revisar"}).json()["items"]], [gasto["id"]])

        # 3) corrige el total (la IA leyó 240, el ticket dice 242) y confirma
        r = self.c.post(f"/v1/invoices/{gasto['id']}/confirm", json={"total": 242.0})
        self.assertEqual(r.json()["status"], "confirmada", r.text)
        self.assertEqual(self.c.get(f"/v1/invoices/{gasto['id']}").json()["total"], 242.0)

        # 4) una factura emitida ya confirmada
        self.factura(cid, tipo="ingreso", emisor_nif="12345678Z", emisor_nombre="Ana", receptor_nif="B46000001", receptor_nombre="Hotel Las Arenas",
                     base=1000.0, iva=210.0, irpf=150.0, total=1060.0, revisada=1, fecha="2026-08-01")

        # 5) resumen e impuestos: 303 = 210 - 42 = 168; 130 = 20 % (1000 - 200) - 150 = 10
        s = self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()
        self.assertEqual({k: s[k] for k in ("vatDue", "irpfDue", "income", "expenses", "toReview", "invoiceCount")},
                         {"vatDue": 168.0, "irpfDue": 10.0, "income": 1000.0, "expenses": 200.0, "toReview": 0, "invoiceCount": 2})
        t = {m["model"]: m for m in self.c.get("/v1/taxes", params={"year": 2026, "q": 3}).json()}
        self.assertEqual((t["303"]["result"], t["130"]["result"]), (168.0, 10.0))

        # 6) exportar el trimestre (CSV con las dos)
        csv_ = self.c.get("/v1/exports", params={"year": 2026, "q": 3, "format": "csv"}).content.decode("utf-8-sig")
        self.assertIn("Ferretería López", csv_); self.assertIn("Hotel Las Arenas", csv_)

        # 7) enlace para el gestor: ve lo mismo sin cuenta; al revocarlo deja de ir
        token = self.c.post("/v1/me/gestor").json()["url"].split("?t=")[1]
        gestor = type(self.c)(self.c.app, base_url="https://api.cuadrano.com")
        v = gestor.get(f"/v1/gestor/{token}", params={"year": 2026, "q": 3}).json()
        self.assertEqual((v["nif"], v["books"], v["toReview"]), ("12345678Z", {"emitidas": 1, "recibidas": 1}, 0))
        self.assertEqual({m["model"]: m["result"] for m in v["models"]}, {"303": 168.0, "130": 10.0})
        libro = gestor.get(f"/v1/gestor/{token}/libro", params={"year": 2026, "q": 3, "book": "recibidas"})
        self.assertIn("Ferretería López", libro.content.decode("utf-8-sig"))
        self.assertTrue(self.c.get("/v1/me/gestor").json()["log"])   # el dueño ve que el gestor entró
        self.c.delete("/v1/me/gestor")
        self.assertEqual(gestor.get(f"/v1/gestor/{token}").status_code, 404)

        # 8) marca el 303 como presentado
        self.assertTrue(self.c.post("/v1/taxes/303/filed", json={"year": 2026, "q": 3, "filed": True}).json()["filed"])

        # 9) se lleva sus datos y borra la cuenta: no queda nada suyo
        self.assertEqual(self.c.get("/v1/me/export").status_code, 200)
        self.assertEqual(self.c.request("DELETE", "/v1/me", json={"password": PW}).status_code, 204)
        self.assertIsNone(auth.usuario_por_email("ana@gmail.com", db=self.path))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM facturas WHERE cliente_id=?", (cid,)), [(0,)])
        self.assertEqual(self.c.get("/v1/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
