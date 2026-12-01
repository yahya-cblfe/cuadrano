"""Gmail, Drive y Telegram son del plan Pro (prueba de 14 días incluida): 403 plan_required en el servidor, las conexiones
existentes se pausan (no se borran) y vuelven al ser Pro. Reenvío, IMAP y subida manual siguen igual. BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
import config
from core import auth
from test_escaneo_responde import EscaneoBase

MSG = "Disponible solo en el plan Pro"
AJUSTES = lambda code: f"{config.api_app_url()}/ajustes?error={code}#fuentes"   # noqa: E731


class Plan(EscaneoBase):
    def gratis(self):   # la prueba de 14 días ya caducó y no hay suscripción
        self.sql("UPDATE pruebas_pro SET inicio=inicio-?", (30 * 86400,))

    def pro(self):
        auth.set_plan(self.u["id"], "pro", db=self.path)

    def sin_pro(self):
        auth.set_plan(self.u["id"], "free", db=self.path)

    def tokens(self):
        return self.sql("SELECT COUNT(*) FROM google_tokens WHERE cliente_id=?", (self.cid,))[0][0]

    def lanzar(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}):
            r = self.c.post("/v1/sources/google/sync")
            if r.status_code == 200: self.esperar(r.json()["jobId"])
        return r

    def test_gratis_no_escanea_ni_cambia_el_escaneo_diario(self):
        self.gratis()
        for r in (self.c.post("/v1/sources/google/sync"), self.c.patch("/v1/sources/google", json={"active": False})):
            self.assertEqual(r.status_code, 403)
            self.assertEqual((r.json()["error"]["code"], r.json()["error"]["message_es"]), ("plan_required", MSG))
        self.assertEqual(self.tokens(), 1)   # en pausa, no borrada
        self.assertFalse(self.F._JOBS)

    def test_prueba_pro_y_vuelta_a_pro_escanean(self):
        self.assertEqual(self.lanzar().status_code, 200)   # prueba activa
        self.gratis(); self.assertEqual(self.lanzar().status_code, 403)   # la prueba termina
        self.pro(); self.assertEqual(self.lanzar().status_code, 200)   # suscripción activa: se reanuda
        self.sin_pro(); self.assertEqual(self.lanzar().status_code, 403)   # la suscripción termina
        self.assertEqual(self.tokens(), 1)

    def test_cancelar_y_estado_son_para_cualquiera(self):
        self.gratis()
        r = self.c.post("/v1/scan/cancel"); self.assertEqual((r.status_code, r.json()), (200, {"ok": True, "state": "idle"}))
        r = self.c.get("/v1/sources/google/scan"); self.assertEqual((r.status_code, r.json()["state"]), (200, "idle"))

    def test_quitar_google_sigue_abierto_a_gratis(self):
        self.gratis()
        self.assertEqual(self.c.request("DELETE", "/v1/sources/google").status_code, 204)
        self.assertEqual(self.tokens(), 0)

    def test_conectar_redirige_a_ajustes_nunca_json(self):
        go = lambda: self.c.get("/v1/sources/google/connect", follow_redirects=False)   # noqa: E731
        self.gratis()
        r = go(); self.assertEqual((r.status_code, r.headers["location"]), (302, AJUSTES("plan_required")))
        self.pro()
        with mock.patch("config.google_sync_enabled", return_value=False):
            r = go(); self.assertEqual((r.status_code, r.headers["location"]), (302, AJUSTES("not_founder")))
        with mock.patch("core.google_oauth.puede_conectar", return_value=False):
            r = go(); self.assertEqual((r.status_code, r.headers["location"]), (302, AJUSTES("no_slot")))
        with mock.patch("core.google_oauth.puede_conectar", return_value=True), \
             mock.patch("core.google_oauth.url_autorizacion", return_value="https://accounts.google.com/x"):
            r = go(); self.assertEqual((r.status_code, r.headers["location"]), (302, "https://accounts.google.com/x"))

    def test_conectar_orden_plan_antes_que_fundadora_antes_que_plaza(self):
        self.gratis()
        with mock.patch("config.google_sync_enabled", return_value=False), mock.patch("core.google_oauth.puede_conectar", return_value=False):
            self.assertEqual(self.c.get("/v1/sources/google/connect", follow_redirects=False).headers["location"], AJUSTES("plan_required"))

    def test_vuelta_de_google(self):
        go = lambda: self.c.get("/v1/sources/google/callback", params={"code": "c", "state": "s"}, follow_redirects=False)   # noqa: E731
        self.gratis()
        with mock.patch("core.google_oauth.callback") as cb:
            r = go(); self.assertEqual((r.status_code, r.headers["location"]), (302, AJUSTES("plan_required")))
            cb.assert_not_called()   # ni se canjea el código
        self.pro()
        for exc, code in ((PermissionError(), "no_slot"), (ValueError(), "state_expired"), (RuntimeError(), "google")):
            with mock.patch("core.google_oauth.callback", side_effect=exc):
                self.assertEqual(go().headers["location"], AJUSTES(code))
        with mock.patch("core.google_oauth.callback", return_value=self.cid):
            self.assertEqual(go().headers["location"], f"{config.api_app_url()}/ajustes#fuentes")

    def test_me_can_use_sources(self):
        me = lambda: self.c.get("/v1/me").json()   # noqa: E731
        m = me(); self.assertEqual((m["canUseSources"], m["basePlan"], m["plan"]), (True, "gratis", "pro"))   # prueba
        self.gratis(); m = me(); self.assertEqual((m["canUseSources"], m["plan"]), (False, "gratis"))
        self.pro(); m = me(); self.assertEqual((m["canUseSources"], m["basePlan"]), (True, "pro"))

    def test_lista_de_fuentes_marca_locked_solo_a_gratis(self):
        por_id = lambda: {s["id"]: s for s in self.c.get("/v1/sources").json()}   # noqa: E731
        s = por_id()
        self.assertFalse(any("locked" in x for x in s.values())); self.assertTrue(s["google"]["active"])   # prueba: nada bloqueado
        self.gratis(); s = por_id()
        self.assertIs(s["google"]["locked"], True); self.assertFalse(s["google"]["active"])
        self.assertIs(s["telegram"]["locked"], True); self.assertEqual(s["telegram"]["detail"], MSG)
        self.assertNotIn("locked", s["subida"]); self.assertNotIn("locked", s["reenvio"])
        self.pro(); self.assertFalse(any("locked" in x for x in por_id().values()))

    def test_el_escaneo_diario_y_sync_server_se_saltan_a_gratis_y_vuelven(self):
        import core.pipeline as P
        from core import storage
        for n in ("factura_drive.pdf", "gmail_ab_x.pdf", "telegram_1_foto.jpg", "imap_ab_y.pdf", "email_ab_z.pdf", "upload_ab_w.pdf"): storage.guardar(f"sync/{self.cid}/{n}", b"%PDF")

        def correr():
            visto, con = [], P.db()
            with mock.patch.object(P, "procesar", side_effect=lambda ruta, *a, **k: visto.append(ruta.name) or "ingreso"), \
                 mock.patch.object(P, "memoria_alta", return_value=False), mock.patch.object(P.config, "sin_sync", return_value=False), \
                 mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])), \
                 mock.patch.object(P, "sync_drive", return_value=[]) as drive, mock.patch.object(P, "sync_gmail", return_value=[]) as gmail:
                P.sincronizar(con, log=lambda *a, **k: None)   # sin `solo`: como el trabajo programado
            con.close()
            return sorted(visto), drive.called or gmail.called
        self.gratis()
        self.assertEqual(correr(), (["email_ab_z.pdf", "imap_ab_y.pdf", "upload_ab_w.pdf"], False))   # reenvío, IMAP y subida siguen; Google y Telegram, en pausa
        self.assertEqual(self.tokens(), 1); self.assertEqual(len(storage.listar(f"sync/{self.cid}")), 6)   # nada se borra
        self.pro()
        visto, _ = correr()
        self.assertEqual(visto, ["email_ab_z.pdf", "factura_drive.pdf", "gmail_ab_x.pdf", "imap_ab_y.pdf", "telegram_1_foto.jpg", "upload_ab_w.pdf"])   # se reanuda

    def test_limite_semanal_de_gratis_sigue_para_lo_que_queda(self):
        """Google ya no llega al límite (403 antes); sigue vigente para el resto de fuentes que escaneen."""
        from core import uso
        self.gratis(); con = __import__("core.pipeline", fromlist=["db"]).db()
        try:
            with mock.patch("core.ia_limites._plan", return_value="free"):
                self.assertTrue(uso.gastar_escaneo(con, self.cid)); self.assertFalse(uso.gastar_escaneo(con, self.cid))
        finally: con.close()


if __name__ == "__main__":
    unittest.main()
