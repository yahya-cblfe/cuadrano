"""La prueba de 14 días ya no empieza sola en producción (Cloud Run): una cuenta Gratis nueva con NIF se queda en Gratis
y no recibe Pro (ni plaza de Gmail/Drive). En local y en las pruebas sigue como antes. BD temporal.

La prueba con tarjeta (Stripe Checkout) anota el NIF solo cuando la suscripción pasa a trialing."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, time, unittest
from datetime import datetime, timezone
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = ""
os.environ["STRIPE_SECRET_KEY"] = "sk_test_dummy"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_dummy"
from tests.test_api import Base, PW
from core import auth, billing, uso
from core.db import connect, init_db
import config
import core.google_oauth as G

P = config.stripe_prices()


class PruebaConTarjeta(Base):
    def test_en_cloud_run_no_hay_prueba_sola(self):
        with mock.patch.dict(os.environ, {"K_SERVICE": "cuadrano-api"}):
            os.environ.pop("PRUEBA_SIN_TARJETA", None)
            self.alta()
            self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
            me = self.c.get("/v1/me").json()
            self.assertEqual(me["plan"], "gratis"); self.assertFalse((me.get("trial") or {}).get("active", False))

    def test_interruptor(self):
        with mock.patch.dict(os.environ, {"K_SERVICE": "x", "PRUEBA_SIN_TARJETA": "1"}): self.assertTrue(uso.prueba_sin_tarjeta())
        with mock.patch.dict(os.environ, {"PRUEBA_SIN_TARJETA": "0"}): self.assertFalse(uso.prueba_sin_tarjeta())
        env = {k: v for k, v in os.environ.items() if k not in ("K_SERVICE", "PRUEBA_SIN_TARJETA")}
        with mock.patch.dict(os.environ, env, clear=True): self.assertTrue(uso.prueba_sin_tarjeta())


class PruebaStripe(unittest.TestCase):
    """Checkout con tarjeta: el NIF se anota solo al pasar a trialing; el webhook concede Pro. Stripe mockeado, BD temporal."""
    def setUp(self):
        from core import esquema
        self._listo = esquema.LISTO
        esquema.LISTO = False
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        self.env = mock.patch.dict(os.environ, {
            "DATABASE_URL": "", "STRIPE_SECRET_KEY": "sk_test_dummy", "STRIPE_WEBHOOK_SECRET": "whsec_dummy",
            "FACTURAS_DB": self.db, "K_SERVICE": "cuadrano-api"})
        self.env.start()
        init_db(connect(self.db)).close()
        auth.init_db(self.db); billing.esquema(connect(self.db))
        self.uid = auth.register("ana@gmail.com", "contraseña123", "12345678Z", db=self.db)
        c = connect(self.db)
        try: self.cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (self.uid,)).fetchone()[0]
        finally: c.close()
        m = mock.patch("core.mailer.enviar", return_value=True); self.enviar = m.start(); self.addCleanup(m.stop)
        self.fin = int(datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc).timestamp())

    def tearDown(self):
        from core import esquema
        esquema.LISTO = self._listo
        self.env.stop()

    def webhook(self, ev):
        with mock.patch("stripe.Webhook.construct_event", return_value=ev):
            return billing.manejar_webhook(b"{}", "sig", db=self.db)

    def creado(self, sub="sub_t", status="trialing"):
        return {"type": "customer.subscription.created", "data": {"object": {
            "id": sub, "customer": "cus_1", "status": status, "cancel_at_period_end": False, "trial_end": self.fin,
            "metadata": {"usuario_id": str(self.uid), "tier": "early", "trial": "1"},
            "items": {"data": [{"price": {"id": P["early_month"], "unit_amount": 900}}]}}}}

    def completado(self, sub="sub_c"):
        return {"type": "checkout.session.completed", "data": {"object": {
            "mode": "subscription", "subscription": sub, "customer": "cus_1", "payment_status": "no_payment_required",
            "client_reference_id": str(self.uid), "metadata": {"tier": "pro", "usuario_id": str(self.uid), "trial": "1"}}}}

    def plan(self):
        c = connect(self.db)
        try: return c.execute("SELECT plan, stripe_status FROM usuarios WHERE id=?", (self.uid,)).fetchone()
        finally: c.close()

    def pruebas(self):
        c = connect(self.db)
        try: return c.execute("SELECT inicio FROM pruebas_pro").fetchall()
        finally: c.close()

    def checkout(self):
        with mock.patch("stripe.checkout.Session.create", return_value={"url": "https://pay"}) as m:
            self.assertEqual(billing.crear_checkout(self.uid, "month", "https://ok", "https://ko", db=self.db), "https://pay")
        return m.call_args.kwargs

    def test_created_trialing_concede_pro_y_anota_el_nif(self):
        r = self.webhook(self.creado())
        self.assertEqual(r["status"], "trialing"); self.assertEqual(self.plan(), ("pro", "trialing"))
        self.assertEqual(self.pruebas(), [(0,)])
        c = connect(self.db)
        try:
            p = uso.prueba(c, self.cid)
            fin = c.execute("SELECT current_period_end, importe_cent FROM subscriptions WHERE stripe_subscription_id='sub_t'").fetchone()
        finally: c.close()
        self.assertFalse(p["active"]); self.assertTrue(p["used"])
        self.assertTrue(str(fin[0]).startswith("2026-11-15")); self.assertEqual(fin[1], 900)
        self.assertEqual(self.enviar.call_count, 1)
        asunto, cuerpo = self.enviar.call_args.args[1], self.enviar.call_args.args[2]
        self.assertEqual(asunto, "Tu prueba de Cuadrano Pro")
        self.assertIn("15/11", cuerpo); self.assertIn("9 €", cuerpo); self.assertNotIn("renueva", cuerpo.lower())

    def test_webhook_duplicado_solo_una_vez(self):
        self.webhook(self.creado()); self.webhook(self.creado())
        self.assertEqual(self.enviar.call_count, 1); self.assertEqual(len(self.pruebas()), 1)
        c = connect(self.db)
        try: n = c.execute("SELECT COUNT(*) FROM subscriptions WHERE stripe_subscription_id='sub_t'").fetchone()[0]
        finally: c.close()
        self.assertEqual(n, 1); self.assertEqual(self.plan()[0], "pro")

    def test_checkout_completed_solo_concede_pro(self):
        with mock.patch("stripe.Subscription.retrieve", side_effect=AssertionError("no hay que llamar a Stripe")):
            r = self.webhook(self.completado())
            self.webhook(self.completado())
        self.assertEqual(r["status"], "trialing"); self.assertEqual(self.plan(), ("pro", "trialing"))
        self.assertEqual(self.pruebas(), [(0,)]); self.assertEqual(self.enviar.call_count, 1)
        self.assertNotIn("renueva", self.enviar.call_args.args[2].lower())

    def test_checkout_abandonado_no_gasta_la_prueba_y_la_segunda_vez_no_hay_trial(self):
        a = self.checkout(); b = self.checkout()
        for kw in (a, b):
            self.assertEqual(kw["subscription_data"]["trial_period_days"], 14)
            self.assertEqual(kw["payment_method_collection"], "always")
            self.assertEqual(kw["metadata"]["trial"], "1")
        self.assertEqual(self.pruebas(), [])
        self.webhook(self.creado())
        c = self.checkout()
        self.assertNotIn("trial_period_days", c["subscription_data"])
        self.assertNotIn("payment_method_collection", c)
        self.assertNotIn("trial", c["metadata"])

    def test_mismo_nif_en_otra_cuenta_no_repite_la_prueba(self):
        self.webhook(self.creado())
        c = connect(self.db)
        try:
            c.execute("UPDATE usuarios SET stripe_status=NULL WHERE id=?", (self.uid,)); c.commit()
        finally: c.close()
        self.assertIsNone(auth.eliminar_cuenta(self.uid, "contraseña123", db=self.db))
        uid2 = auth.register("otra@gmail.com", "contraseña123", "12345678Z", db=self.db)
        with mock.patch("stripe.checkout.Session.create", return_value={"url": "https://pay"}) as m:
            billing.crear_checkout(uid2, "month", "https://ok", "https://ko", db=self.db)
        self.assertNotIn("trial_period_days", m.call_args.kwargs["subscription_data"])
        c = connect(self.db)
        try: n = c.execute("SELECT COUNT(*) FROM pruebas_pro").fetchone()[0]
        finally: c.close()
        self.assertEqual(n, 1)

    def test_prueba_sin_tarjeta_en_curso_no_se_pisa(self):
        c = connect(self.db)
        try:
            uso.empezar_prueba(c, self.cid)
            antes = c.execute("SELECT inicio FROM pruebas_pro").fetchone()[0]
        finally: c.close()
        self.assertGreater(antes, 0)
        self.assertNotIn("trial_period_days", self.checkout()["subscription_data"])
        self.webhook(self.creado())
        c = connect(self.db)
        try: despues = c.execute("SELECT inicio FROM pruebas_pro").fetchone()[0]
        finally: c.close()
        self.assertEqual(despues, antes); self.assertEqual(self.plan()[0], "pro")


class PlazasLedger(unittest.TestCase):
    """La plaza de Gmail/Drive se anota al conectar y no vuelve: ni al desconectar ni al borrar la cuenta."""
    def setUp(self):
        from core import esquema
        self._listo = esquema.LISTO
        esquema.LISTO = False
        self.db = os.path.join(tempfile.mkdtemp(), "p.db")
        self.env = mock.patch.dict(os.environ, {
            "DATABASE_URL": "", "FACTURAS_DB": self.db, "GOOGLE_SYNC_LIMIT": "1", "K_SERVICE": "cuadrano-api"})
        self.env.start()
        init_db(connect(self.db)).close(); auth.init_db(self.db); billing.esquema(connect(self.db))

    def tearDown(self):
        from core import esquema
        esquema.LISTO = self._listo
        self.env.stop()

    def alta(self, email, nif):
        uid = auth.register(email, "contraseña123", nif, db=self.db)
        c = connect(self.db)
        try: cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        finally: c.close()
        return uid, cid

    def n(self):
        c = connect(self.db)
        try:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='plazas_google'").fetchone(): return 0
            return c.execute("SELECT COUNT(*) FROM plazas_google").fetchone()[0]
        finally: c.close()

    def test_alta_gratis_no_ocupa_y_la_plaza_sobrevive(self):
        uid, cid = self.alta("ana@gmail.com", "12345678Z")
        _, otro = self.alta("b@gmail.com", "11111111H")
        c = connect(self.db)
        try:
            self.assertEqual(self.n(), 0)
            self.assertTrue(G.plaza(c, cid)); self.assertTrue(G.plaza(c, otro))
            c.execute("UPDATE usuarios SET plan='pro' WHERE cliente_id=?", (cid,))
            G._states(c).execute("INSERT INTO oauth_states VALUES ('st', ?, 'v', ?)", (cid, time.time())); c.commit()
        finally: c.close()
        fl = mock.MagicMock()
        with mock.patch.object(G, "_flow", return_value=fl), mock.patch.object(G, "_email_google", return_value="ana@gmail.com"), \
                mock.patch.object(G, "guardar"), mock.patch("core.pipeline.olvidar_sync_gmail"), \
                mock.patch("core.pipeline.sincronizar_ahora"), \
                mock.patch("core.oauth_nav.comprobar", return_value=True):   # mismo navegador (core.oauth_nav, probado aparte)
            self.assertEqual(G.callback(connect(self.db), "code", "st", cid), cid)
            c = connect(self.db)
            try: G._states(c).execute("INSERT INTO oauth_states VALUES ('st2', ?, 'v', ?)", (cid, time.time())); c.commit()
            finally: c.close()
            G.callback(connect(self.db), "code", "st2", cid)
        self.assertEqual(self.n(), 1)
        c = connect(self.db)
        try:
            c.execute("INSERT INTO google_tokens (cliente_id, token_enc, updated_at) VALUES (?, 'no-es-fernet', 'x')", (cid,)); c.commit()
        finally: c.close()
        self.assertTrue(G.desconectar(cid))
        self.assertEqual(self.n(), 1)
        c = connect(self.db)
        try: self.assertIsNone(c.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (cid,)).fetchone())
        finally: c.close()
        self.assertIsNone(auth.eliminar_cuenta(uid, "contraseña123", db=self.db))
        self.assertEqual(self.n(), 1)
        _, cid2 = self.alta("ana2@gmail.com", "12345678Z")
        _, cid3 = self.alta("c@gmail.com", "22222222J")
        c = connect(self.db)
        try:
            self.assertEqual(self.n(), 1)
            self.assertTrue(G.plaza(c, cid2))    # el mismo NIF ya tenía la plaza
            self.assertFalse(G.plaza(c, cid3))   # otro NIF, cupo lleno, nunca conectó
        finally: c.close()

    def test_el_fundador_no_se_queda_sin_gmail(self):
        _, a = self.alta("a@gmail.com", "12345678Z")
        uid_b, b = self.alta("b@gmail.com", "11111111H")
        c = connect(self.db)
        try:
            G.ocupar_plaza(c, a)
            self.assertFalse(G.plaza(c, b))
            c.execute("""INSERT INTO subscriptions (stripe_subscription_id, usuario_id, tier, status, created, activated_at, updated_at)
                         VALUES ('sub_f', ?, 'early', 'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')""",
                      (uid_b,))
            c.commit()
            self.assertTrue(G.plaza(c, b))
            G.ocupar_plaza(c, b)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM plazas_google").fetchone()[0], 2)
            self.assertTrue(G.plaza(c, b))
        finally: c.close()


if __name__ == "__main__":
    unittest.main()

