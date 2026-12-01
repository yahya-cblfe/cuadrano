import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
"""Billing con Stripe mockeado, sobre una BD SQLite temporal nueva (no toca facturas.db)."""
import os, sys, sqlite3, tempfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = ""
os.environ["EARLY_BIRD_LIMIT"] = "2"; os.environ["STRIPE_SECRET_KEY"] = "sk_test_dummy"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_dummy"
import config
from core import auth, billing

P = config.stripe_prices()
DB = os.path.join(tempfile.mkdtemp(), "billing_test.db")
auth.init_db(DB)
c = sqlite3.connect(DB)
for i in (101, 102, 103): c.execute("INSERT INTO usuarios (id,email) VALUES (?,?)", (i, f"u{i}@test.local"))
c.commit(); c.close()

def plan(uid):
    c = sqlite3.connect(DB); r = c.execute("SELECT plan FROM usuarios WHERE id=?", (uid,)).fetchone()[0]; c.close(); return r

def webhook(ev):
    with mock.patch("stripe.Webhook.construct_event", return_value=ev) as m:
        r = billing.manejar_webhook(b"{}", "sig", db=DB)
        m.assert_called_once_with(b"{}", "sig", "whsec_dummy")
    return r

def completed(uid, sub, tier):
    return {"type": "checkout.session.completed", "data": {"object": {"mode": "subscription",
            "subscription": sub, "customer": f"cus_{uid}", "client_reference_id": str(uid), "metadata": {"tier": tier}}}}

def sub_ev(t, uid, sub, status, price):
    return {"type": t, "data": {"object": {"id": sub, "customer": f"cus_{uid}", "status": status,
            "metadata": {"usuario_id": str(uid)}, "items": {"data": [{"price": {"id": price}}]}}}}

def checkout_price(uid, iv):
    with mock.patch("stripe.checkout.Session.create", return_value={"url": "https://x"}) as m:
        assert billing.crear_checkout(uid, iv, "https://ok", "https://ko", db=DB) == "https://x"
    kw = m.call_args.kwargs
    assert kw["mode"] == "subscription" and kw["client_reference_id"] == str(uid)
    return kw["line_items"][0]["price"], kw["metadata"]["tier"]

def test_all():
    assert billing.plazas_restantes(DB) == 2
    assert checkout_price(101, "month") == (P["early_month"], "early")
    assert checkout_price(101, "year") == (P["early_year"], "early")
    webhook(completed(101, "sub_1", "early")); assert plan(101) == "pro" and billing.plazas_restantes(DB) == 1
    webhook(sub_ev("customer.subscription.updated", 101, "sub_1", "active", P["early_month"]))
    assert billing.plazas_restantes(DB) == 1          # mismo usuario no cuenta dos veces
    webhook(completed(102, "sub_2", "early")); assert billing.plazas_restantes(DB) == 0
    assert checkout_price(103, "month") == (P["pro_month"], "pro")    # limite alcanzado -> pro
    webhook(sub_ev("customer.subscription.deleted", 101, "sub_1", "canceled", P["early_month"]))
    assert plan(101) == "free" and billing.plazas_restantes(DB) == 0  # cancelar no libera plaza
    webhook(completed(103, "sub_3", "early")); assert plan(103) == "pro"   # carrera: se respeta
    webhook(sub_ev("customer.subscription.updated", 103, "sub_3", "unpaid", P["early_month"])); assert plan(103) == "free"
    assert webhook({"type": "invoice.paid", "data": {"object": {}}}) == {"ignored": "invoice.paid"}
    with mock.patch("stripe.Webhook.construct_event", side_effect=ValueError("bad")):
        try: billing.manejar_webhook(b"x", "bad", db=DB); assert False
        except ValueError: pass

if __name__ == "__main__":
    test_all(); print("OK test_billing")
