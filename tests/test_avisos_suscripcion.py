"""Avisos de suscripción: bienvenida por correo (una vez, aunque Stripe reintente el webhook), cancelación en la app
(y se marca leída al reactivar) y recordatorio el día antes, una vez por periodo. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = ""
os.environ["STRIPE_SECRET_KEY"] = "sk_test_dummy"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_dummy"
from core import auth, avisos, billing
from core.db import connect, init_db
import config

P = config.stripe_prices()


class Suscripcion(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "s.db")
        init_db(connect(self.db)).close()
        auth.init_db(self.db); billing.esquema(connect(self.db))
        self.uid = auth.register("ana@gmail.com", "contraseña123", "12345678Z", db=self.db)
        c = connect(self.db)
        try: self.cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (self.uid,)).fetchone()[0]
        finally: c.close()
        m = mock.patch("core.mailer.enviar", return_value=True); self.enviar = m.start(); self.addCleanup(m.stop)
        self.fin_ts = int(datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc).timestamp())

    def webhook(self, ev):
        with mock.patch("stripe.Webhook.construct_event", return_value=ev):
            return billing.manejar_webhook(b"{}", "sig", db=self.db)

    def completed(self, sub="sub_1"):
        return {"type": "checkout.session.completed", "data": {"object": {"mode": "subscription", "subscription": sub,
                "customer": "cus_1", "client_reference_id": str(self.uid), "payment_status": "paid",
                "metadata": {"tier": "pro", "usuario_id": str(self.uid)}}}}

    def updated(self, status="active", cancel=False, end=None, price=None, amount=None, sub="sub_1"):
        item = {"id": price or P["pro_month"]}
        if amount is not None: item["unit_amount"] = amount
        o = {"id": sub, "customer": "cus_1", "status": status, "cancel_at_period_end": cancel,
             "metadata": {"usuario_id": str(self.uid)}, "items": {"data": [{"price": item}]}}
        if end is not None: o["current_period_end"] = end
        return {"type": "customer.subscription.updated", "data": {"object": o}}

    def avisos(self, tipo=None):
        c = connect(self.db)
        try:
            items = avisos.sin_leer(c, self.cid)
            return [i for i in items if i["kind"] == tipo] if tipo else items
        finally: c.close()

    def test_bienvenida_una_vez_aunque_stripe_reintente(self):
        self.assertEqual(self.webhook(self.completed())["status"], "active")
        self.webhook(self.completed())   # reintento del mismo checkout
        self.webhook(self.updated())     # subscription.updated active, detrás
        self.assertEqual(self.enviar.call_count, 1)
        para, asunto, cuerpo = self.enviar.call_args.args
        self.assertEqual(para, "ana@gmail.com"); self.assertIn("Pro", asunto)
        self.assertIn("Gmail", cuerpo); self.assertIn("Telegram", cuerpo); self.assertIn("IMAP", cuerpo)
        self.assertTrue(cuerpo.strip().endswith("Cuadrano"))
        self.assertEqual(self.avisos("suscrita"), [])   # el alta es solo correo

    def test_webhook_roto_no_tumba_el_pago(self):
        with mock.patch("core.avisos.tras_webhook", side_effect=RuntimeError("x")):
            r = self.webhook(self.completed())
        self.assertEqual(r["ok"], "checkout.session.completed"); self.assertEqual(r["status"], "active")

    def test_cancelar_y_reactivar(self):
        self.webhook(self.updated(cancel=True, end=self.fin_ts))
        self.webhook(self.updated(cancel=True, end=self.fin_ts))   # reintento
        items = self.avisos("cancelada")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Has cancelado Pro: sigue activo hasta el 15/11. ¿Reactivar?")
        self.assertEqual(items[0]["link"], "/ajustes#plan")
        self.webhook(self.updated(cancel=False, end=self.fin_ts))   # reactivada en el portal
        self.assertEqual(self.avisos("cancelada"), [])
        self.webhook(self.updated(cancel=True, end=self.fin_ts))   # vuelve a cancelar: aviso nuevo
        self.assertEqual(len(self.avisos("cancelada")), 1)
        stripe = mock.MagicMock(); stripe.Subscription.modify.return_value = {"current_period_end": self.fin_ts}
        with mock.patch.object(billing, "_stripe", return_value=stripe):
            self.assertTrue(billing.reactivar(self.uid, db=self.db))
        self.assertEqual(self.avisos("cancelada"), [])

    def test_cancelar_desde_la_app_no_se_duplica_con_el_webhook(self):
        stripe = mock.MagicMock(); stripe.Subscription.modify.return_value = {"current_period_end": self.fin_ts, "status": "active"}
        with mock.patch.object(billing, "_stripe", return_value=stripe):
            # sin fila previa: primero el alta, luego cancelar
            self.webhook(self.updated(end=self.fin_ts))
            billing.cancelar(self.uid, db=self.db)
        self.webhook(self.updated(cancel=True, end=self.fin_ts))
        self.assertEqual(len(self.avisos("cancelada")), 1)

    def _sub(self, sub, horas, price=None, cent=None, cancela=0, status="active"):
        fin = (self.ahora + timedelta(hours=horas)).isoformat(timespec="seconds").replace("+00:00", "Z")
        c = connect(self.db)
        try:
            c.execute("""INSERT INTO subscriptions (stripe_subscription_id, usuario_id, price_id, tier, status,
                         current_period_end, cancel_at_period_end, importe_cent)
                         VALUES (?,?,?,?,?,?,?,?)""",
                      (sub, self.uid, price or P["pro_month"], "pro", status, fin, cancela, cent))
            c.commit()
        finally: c.close()
        return fin

    def recordar(self):
        c = connect(self.db)
        try: return avisos.recordatorios_renovacion(c, ahora=self.ahora)
        finally: c.close()

    def test_recordatorio_una_vez_por_periodo(self):
        self.ahora = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        self._sub("sub_ok", 36)                 # dentro de 24–48 h
        self._sub("sub_pronto", 10)             # demasiado cerca
        self._sub("sub_lejos", 72)              # demasiado pronto
        self._sub("sub_cancela", 36, cancela=1)
        self.assertEqual(self.recordar(), 1)
        self.assertEqual(self.recordar(), 0)    # el mismo periodo no se repite
        items = self.avisos("renovacion")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Tu suscripción Pro se renueva mañana (12 €)")
        self.assertEqual(items[0]["link"], "/ajustes#plan")
        self.assertEqual(self.enviar.call_count, 1)
        self.assertIn("Ajustes › Plan", self.enviar.call_args.args[2]); self.assertTrue(self.enviar.call_args.args[2].strip().endswith("Cuadrano"))
        c = connect(self.db)
        try:
            fin2 = (self.ahora + timedelta(hours=30)).isoformat(timespec="seconds").replace("+00:00", "Z")
            c.execute("UPDATE subscriptions SET current_period_end=? WHERE stripe_subscription_id='sub_ok'", (fin2,)); c.commit()
        finally: c.close()
        self.enviar.reset_mock()
        self.assertEqual(self.recordar(), 1)    # el periodo siguiente, otra vez
        self.assertEqual(self.enviar.call_count, 1)

    def test_recordatorio_precio_de_stripe_y_sin_correo_si_esta_apagado(self):
        self.ahora = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        self._sub("sub_early", 30, price=P["early_year"])
        self.assertEqual(self.recordar(), 1)
        self.assertIn("(90 €)", self.avisos("renovacion")[0]["title"])
        c = connect(self.db)
        try:
            c.execute("UPDATE clientes SET aviso_email=0 WHERE id=?", (self.cid,))
            c.execute("DELETE FROM subscriptions WHERE stripe_subscription_id='sub_early'")
            c.execute("DELETE FROM avisos"); c.execute("DELETE FROM avisos_envio"); c.commit()
        finally: c.close()
        self.enviar.reset_mock()
        self._sub("sub_stripe", 40, price="price_desconocido", cent=1500)
        self.assertEqual(self.recordar(), 1)
        self.assertIn("(15 €)", self.avisos("renovacion")[0]["title"])
        self.enviar.assert_not_called()   # el aviso en la app sí; el correo, no

    def test_recordatorio_de_prueba_no_dice_que_se_renueva(self):
        self.ahora = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        self._sub("sub_trial", 30, cent=900, status="trialing")
        self.assertEqual(self.recordar(), 1)
        titulo = self.avisos("renovacion")[0]["title"]
        self.assertEqual(titulo, "Tu prueba termina mañana: se cobrarán 9 €. Si no quieres seguir, cancélala en Ajustes › Plan.")
        self.assertNotIn("renueva", titulo.lower())
        self.assertNotIn("renueva", self.enviar.call_args.args[2].lower())
        self.assertIn("Ajustes › Plan", self.enviar.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
