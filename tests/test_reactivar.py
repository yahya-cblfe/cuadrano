"""Reactivar la suscripción tras «Cancelar», mientras dura el periodo pagado: Stripe cancel_at_period_end=False y /me deja de
decir «cancelada». Sin suscripción viva: 409. Stripe simulado; BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import billing
from core.db import connect, init_db


class Reactivar(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "b.db"); init_db(connect(self.db)).close()
        c = connect(self.db); billing.esquema(c)
        c.execute("INSERT INTO subscriptions (stripe_subscription_id, usuario_id, status, tier, cancel_at_period_end) VALUES ('sub_1', 7, 'active', 'pro', 1)")
        c.commit(); c.close()
        stripe = mock.MagicMock(); stripe.Subscription.modify.return_value = {"current_period_end": 1798761600}
        p = mock.patch.object(billing, "_stripe", return_value=stripe); p.start(); self.addCleanup(p.stop)
        self.stripe = stripe

    def cancela(self):
        c = connect(self.db)
        try: return c.execute("SELECT cancel_at_period_end FROM subscriptions WHERE stripe_subscription_id='sub_1'").fetchone()[0]
        finally: c.close()

    def test_reactiva_y_se_renueva(self):
        fin = billing.reactivar(7, db=self.db)
        self.assertTrue(fin.startswith("2027-"))
        self.stripe.Subscription.modify.assert_called_once_with("sub_1", cancel_at_period_end=False)
        self.assertEqual(self.cancela(), 0)

    def test_sin_suscripcion_viva(self):
        self.assertIsNone(billing.reactivar(99, db=self.db)); self.stripe.Subscription.modify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
