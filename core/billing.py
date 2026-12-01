"""Suscripciones con Stripe (Checkout + webhook). Precios con IVA incluido.

Oferta early bird: los primeros EARLY_BIRD_LIMIT usuarios que activan una suscripcion pagan el precio early
de por vida. Las plazas no se liberan al cancelar. stripe se importa de forma perezosa."""
import logging
from datetime import datetime, timezone

import config
from core import auth
from core import db as _db

log = logging.getLogger("billing")
ACTIVOS = ("active", "trialing", "past_due")

SCHEMA = """CREATE TABLE IF NOT EXISTS subscriptions (
    stripe_subscription_id TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL, stripe_customer_id TEXT,
    price_id TEXT, tier TEXT, status TEXT, created TEXT, activated_at TEXT, updated_at TEXT)"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def esquema(c) -> None:
    c.execute(SCHEMA); c.commit()
    _db.add_col(c, "subscriptions", "current_period_end", "TEXT")     # ISO UTC; lo mantiene el webhook (GET /me sin llamar a Stripe)
    _db.add_col(c, "subscriptions", "cancel_at_period_end", "INTEGER DEFAULT 0")
    _db.add_col(c, "subscriptions", "importe_cent", "INTEGER")   # céntimos con IVA (unit_amount de Stripe); el recordatorio no inventa el precio
    c.execute("""CREATE TABLE IF NOT EXISTS avisos_envio (cliente_id INTEGER NOT NULL, tipo TEXT NOT NULL, clave TEXT NOT NULL, ts REAL,
        PRIMARY KEY (cliente_id, tipo, clave))""")


def _con(db=None):
    from core import esquema as _esq
    if not _esq.LISTO: auth.init_db(db)
    c = _db.connect(db or config.DB_PATH, timeout=30)
    if not _esq.LISTO: esquema(c)   # en la API ya se hizo al arrancar
    return c


def _iso(ts) -> str | None:
    return datetime.fromtimestamp(int(ts), timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if ts else None


def _fin_periodo(s) -> str | None:
    fin = s.get("trial_end") if s.get("status") == "trialing" and s.get("trial_end") else None
    if not fin: fin = s.get("current_period_end")
    if not fin:   # API de Stripe nueva: el periodo va en cada línea
        try: fin = s["items"]["data"][0]["current_period_end"]
        except (KeyError, IndexError, TypeError): fin = s.get("cancel_at")
    return _iso(fin)


def _guardar_periodo(sub_id: str, fin: str | None, cancela: bool, db: str | None = None, c=None) -> None:
    propia = c is None
    c = c or _con(db)
    try:
        c.execute("UPDATE subscriptions SET current_period_end=COALESCE(?, current_period_end), cancel_at_period_end=? "
                  "WHERE stripe_subscription_id=?", (fin, 1 if cancela else 0, sub_id)); c.commit()
    finally:
        if propia: c.close()


def estado(usuario_id: int, db: str | None = None) -> dict | None:
    """Suscripción más reciente para GET /me, de la BD local (sin llamar a Stripe). None si nunca se ha suscrito."""
    c = _con(db)
    try:
        r = c.execute("""SELECT status, current_period_end, cancel_at_period_end, importe_cent, price_id FROM subscriptions
                         WHERE usuario_id=? ORDER BY updated_at DESC LIMIT 1""", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r: return None
    viva, cancela = r[0] in ACTIVOS, bool(r[2])
    from core.avisos import importe_centimos
    return {"status": r[0], "cancelAtPeriodEnd": cancela, "renewsAt": r[1] if viva and not cancela else None,
            "endsAt": r[1] if cancela or not viva else None, "amountCents": importe_centimos(r[4], r[3])}


def _stripe():
    import stripe
    stripe.api_key = config.stripe_secret_key()
    if not stripe.api_key: raise RuntimeError("Falta STRIPE_SECRET_KEY")
    return stripe


def tier_de_precio(price_id: str | None) -> str | None:
    p = config.stripe_prices()
    if price_id in (p["early_month"], p["early_year"]): return "early"
    if price_id in (p["pro_month"], p["pro_year"]): return "pro"
    return None


def plazas_restantes(db: str | None = None) -> int:
    """Plazas de precio fundador libres: LIMIT menos usuarios distintos que alguna vez activaron una suscripción early.
    No es el cupo de Gmail/Drive (core.google_oauth.plaza, tabla plazas_google, config.google_sync_limit): ese cuenta
    permisos de Google ya concedidos y no se libera; este cuenta el precio de 9 € y tampoco se libera al cancelar."""
    c = _con(db)
    try:
        n = c.execute("SELECT COUNT(DISTINCT usuario_id) FROM subscriptions "
                      "WHERE tier='early' AND activated_at IS NOT NULL").fetchone()[0]
    finally:
        c.close()
    return max(0, config.early_bird_limit() - int(n or 0))


def precio_para(intervalo: str = "month", db: str | None = None) -> tuple[str, str]:
    """(price_id, tier) segun plazas early restantes."""
    if intervalo not in ("month", "year"): raise ValueError(f"intervalo invalido: {intervalo!r}")
    tier = "early" if plazas_restantes(db) > 0 else "pro"
    return config.stripe_prices()[f"{tier}_{intervalo}"], tier


def crear_checkout(usuario_id: int, intervalo: str = "month", success_url: str = "",
                   cancel_url: str = "", db: str | None = None) -> str:
    """Crea una Stripe Checkout Session (mode=subscription) y devuelve su URL.
    Si el NIF aún no está en pruebas_pro, la suscripción lleva 14 días de prueba y Checkout pide tarjeta
    (payment_method_collection=always): el cobro es el día 15. No anota el NIF aquí: un checkout abandonado no gasta la prueba."""
    price, tier = precio_para(intervalo, db)
    dias = _dias_prueba(usuario_id, db)
    meta = {"usuario_id": str(usuario_id), "tier": tier}
    if dias: meta["trial"] = "1"
    sub = {"metadata": meta}
    if dias: sub["trial_period_days"] = dias
    kw = dict(mode="subscription", line_items=[{"price": price, "quantity": 1}],
              client_reference_id=str(usuario_id), success_url=success_url, cancel_url=cancel_url,
              metadata=meta, subscription_data=sub)
    if dias: kw["payment_method_collection"] = "always"   # con prueba, Stripe no cobra hoy: la tarjeta hay que pedirla
    s = _stripe().checkout.Session.create(**kw)
    return s["url"]


def _dias_prueba(usuario_id: int, db: str | None) -> int | None:
    """14 si el NIF del usuario no está en pruebas_pro. None sin NIF o si esa prueba ya se usó. No escribe nada."""
    from core import uso
    c = _con(db)
    try:
        r = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
        if not r or not r[0]: return None
        k = uso.clave(c, int(r[0]))
        if not str(k).startswith("nif:"): return None
        uso._tabla_prueba(c)
        try: usado = c.execute("SELECT 1 FROM pruebas_pro WHERE clave=?", (k,)).fetchone()
        except Exception: return uso.PRUEBA_DIAS  # noqa: BLE001  (tabla aún no migrada: no podemos saber que se usó)
        return None if usado else uso.PRUEBA_DIAS
    finally:
        c.close()


def crear_portal(usuario_id: int, return_url: str = "", db: str | None = None) -> str | None:
    """URL del portal de cliente de Stripe (cambiar tarjeta, facturas, cancelar). None si nunca se ha suscrito."""
    c = _con(db)
    try:
        r = c.execute("SELECT stripe_customer_id FROM subscriptions WHERE usuario_id=? AND stripe_customer_id IS NOT NULL "
                      "ORDER BY updated_at DESC LIMIT 1", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r: return None
    return _stripe().billing_portal.Session.create(customer=r[0], return_url=return_url)["url"]


def _suscripcion(usuario_id: int, db: str | None = None):
    """(stripe_subscription_id, tier) de la suscripción viva del usuario, o None."""
    c = _con(db)
    try:
        return c.execute("SELECT stripe_subscription_id, tier FROM subscriptions WHERE usuario_id=? AND status IN (?,?,?) "
                         "ORDER BY updated_at DESC LIMIT 1", (int(usuario_id), *ACTIVOS)).fetchone()
    finally:
        c.close()


def _importe_evento(o) -> int | None:
    """Céntimos del precio en el evento de Stripe (unit_amount, IVA incluido). None si no viene."""
    try:
        price = o["items"]["data"][0]["price"]
        amt = price.get("unit_amount") if hasattr(price, "get") else None
        return int(amt) if amt is not None else None
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def cancelar(usuario_id: int, db: str | None = None) -> str | None:
    """Cancela al final del periodo ya pagado. Devuelve cuándo termina (ISO UTC) o None si no hay suscripción."""
    r = _suscripcion(usuario_id, db)
    if not r: return None
    s = _stripe().Subscription.modify(r[0], cancel_at_period_end=True)
    fin = _fin_periodo(s)
    _guardar_periodo(r[0], fin, True, db)
    try:
        from core import avisos
        avisos.tras_cancelacion(usuario_id, r[0], fin, db)
    except Exception as e:  # noqa: BLE001  (el aviso nunca rompe la cancelación)
        log.warning("aviso de cancelación: %s", type(e).__name__)
    return fin or ""


def reactivar(usuario_id: int, db: str | None = None) -> str | None:
    """Deshace «Cancelar» mientras sigue el periodo pagado (Stripe: cancel_at_period_end=False): Pro sigue y se renueva.
    Devuelve la próxima renovación (ISO UTC, o "" si Stripe no la da) o None si no hay suscripción viva que reactivar."""
    r = _suscripcion(usuario_id, db)
    if not r: return None
    s = _stripe().Subscription.modify(r[0], cancel_at_period_end=False)
    fin = _fin_periodo(s)
    _guardar_periodo(r[0], fin, False, db)
    try:
        from core import avisos
        avisos.tras_reactivacion(usuario_id, db)
    except Exception as e:  # noqa: BLE001
        log.warning("aviso de reactivación: %s", type(e).__name__)
    return fin or ""


def cambiar_periodo(usuario_id: int, intervalo: str, db: str | None = None) -> bool:
    """Pasa la suscripción a mensual o anual con el mismo tier (el fundador sigue siéndolo). False si no hay suscripción."""
    if intervalo not in ("month", "year"): raise ValueError(intervalo)
    r = _suscripcion(usuario_id, db)
    if not r: return False
    st = _stripe()
    s = st.Subscription.retrieve(r[0])
    item = s["items"]["data"][0]
    precio = config.stripe_prices()[f"{'early' if r[1] == 'early' else 'pro'}_{intervalo}"]
    if item["price"]["id"] != precio:
        st.Subscription.modify(r[0], items=[{"id": item["id"], "price": precio}], proration_behavior="create_prorations",
                               cancel_at_period_end=False)
    return True


def _upsert(c, sub_id, usuario_id, customer, price_id, tier, status) -> None:
    now = _now()
    act = now if status in ACTIVOS else None
    c.execute("""INSERT INTO subscriptions (stripe_subscription_id, usuario_id, stripe_customer_id, price_id,
                 tier, status, created, activated_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)
                 ON CONFLICT (stripe_subscription_id) DO UPDATE SET
                 stripe_customer_id=COALESCE(excluded.stripe_customer_id, subscriptions.stripe_customer_id),
                 price_id=COALESCE(excluded.price_id, subscriptions.price_id),
                 tier=COALESCE(excluded.tier, subscriptions.tier), status=excluded.status,
                 activated_at=COALESCE(subscriptions.activated_at, excluded.activated_at),
                 updated_at=excluded.updated_at""",
              (sub_id, usuario_id, customer, price_id, tier, status, now, act, now))
    activo = c.execute("SELECT COUNT(*) FROM subscriptions WHERE usuario_id=? AND status IN (?,?,?)",
                       (usuario_id, *ACTIVOS)).fetchone()[0]
    c.execute("UPDATE usuarios SET plan=?, stripe_status=? WHERE id=?",
              ("pro" if activo else "free", status, usuario_id))
    if activo: auth.descartar_checkout_pendiente(usuario_id, con=c)   # Pro activado por Stripe: ya no hay pago pendiente
    c.commit()


def _datos_sub(o, meta) -> tuple:
    """(status, price_id, tier, (fin, cancela), importe_cent) de un objeto suscripción de Stripe."""
    status = o.get("status")
    try: price = o["items"]["data"][0]["price"]["id"]
    except (KeyError, IndexError, TypeError): price = None
    tier = tier_de_precio(price) or (meta or {}).get("tier")
    return status, price, tier, (_fin_periodo(o), bool(o.get("cancel_at_period_end"))), _importe_evento(o)


def _recuperar_sub(sub_id: str):
    """Suscripción de Stripe como dict, o None si no se puede leer (el webhook no debe depender de ello).
    Con la clave de los tests (sk_test_dummy) no se llama a la red."""
    if not sub_id: return None
    clave = config.stripe_secret_key() or ""
    if clave in ("", "sk_test_dummy") or clave.endswith("_dummy"): return None
    try: s = _stripe().Subscription.retrieve(sub_id)
    except Exception as e:  # noqa: BLE001
        log.warning("no se pudo leer la suscripción del checkout: %s", type(e).__name__); return None
    if isinstance(s, dict): return s
    to = getattr(s, "to_dict", None)
    if callable(to):
        try: return to()
        except Exception: pass  # noqa: BLE001
    return s if hasattr(s, "get") else None


def _anotar_prueba(c, uid: int, status: str) -> None:
    """El NIF entra en pruebas_pro solo cuando la suscripción está trialing. Un checkout a medias no llega aquí."""
    if status != "trialing": return
    r = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (int(uid),)).fetchone()
    if not r or not r[0]: return
    from core import uso
    uso.marcar_prueba_usada(c, int(r[0]))


def manejar_webhook(payload: bytes, sig_header: str | None, db: str | None = None) -> dict:
    """Verifica la firma (STRIPE_WEBHOOK_SECRET) y aplica el evento. ValueError si firma/payload invalidos.
    Pro se concede con status en ACTIVOS (active, trialing, past_due), no solo con 'active'. Una prueba nace
    ya en trialing (customer.subscription.created); puede no haber 'updated' hasta que termina."""
    import json, stripe
    secreto = config.stripe_webhook_secret()
    if not secreto: raise RuntimeError("Falta STRIPE_WEBHOOK_SECRET")
    try:
        ev = stripe.Webhook.construct_event(payload, sig_header, secreto)
        if not isinstance(ev, dict): ev = json.loads(payload)  # firma ya verificada; stripe>=8 no devuelve dicts (StripeObject sin .get)
    except Exception as e:  # SignatureVerificationError / ValueError
        raise ValueError(f"webhook invalido: {type(e).__name__}") from e
    tipo, o = ev["type"], ev["data"]["object"]
    importe, periodo, recuperada = None, (None, False), False
    if tipo == "checkout.session.completed":
        if o.get("mode") != "subscription" or not o.get("subscription"): return {"ignored": tipo}
        if o.get("payment_status") not in (None, "paid", "no_payment_required"):
            # pago asíncrono aún sin cobrar: el plan se activa con customer.subscription.created/updated al entrar en ACTIVOS
            return {"ignored": tipo}
        meta = dict(o.get("metadata") or {})
        uid = int(o.get("client_reference_id") or meta.get("usuario_id"))
        sub_ref, customer = o["subscription"], o.get("customer")
        if isinstance(sub_ref, dict): sub_id, o_sub = sub_ref.get("id"), sub_ref
        else: sub_id, o_sub = sub_ref, _recuperar_sub(sub_ref)
        if o_sub:
            recuperada = True
            status, price, tier, periodo, importe = _datos_sub(o_sub, meta)
            if not status: status = "trialing" if str(meta.get("trial")) == "1" else "active"
        else:
            tier, price = meta.get("tier"), None
            status = "trialing" if str(meta.get("trial")) == "1" else "active"
    elif tipo in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        meta = o.get("metadata") or {}
        if not meta.get("usuario_id"): return {"ignored": tipo}
        uid, sub_id, customer = int(meta["usuario_id"]), o["id"], o.get("customer")
        status, price, tier, periodo, importe = _datos_sub(o, meta)
        if tipo.endswith("deleted"): status = "canceled"
    else:
        return {"ignored": tipo}
    c = _con(db)
    try:
        if tipo == "checkout.session.completed" and not recuperada and status == "active":
            ya = c.execute("SELECT status FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)).fetchone()
            if ya and ya[0] == "trialing": status = "trialing"   # el checkout no pisa una prueba que ya anotó subscription.created
        antes = c.execute("SELECT status, cancel_at_period_end FROM subscriptions WHERE stripe_subscription_id=?", (sub_id,)).fetchone()
        antes_status, antes_cancela = (antes[0], bool(antes[1])) if antes else (None, False)
        nuevo_early = tier == "early" and not c.execute(
            "SELECT 1 FROM subscriptions WHERE usuario_id=? AND tier='early' AND activated_at IS NOT NULL",
            (uid,)).fetchone()
        if nuevo_early and status in ACTIVOS:
            n = c.execute("SELECT COUNT(DISTINCT usuario_id) FROM subscriptions "
                          "WHERE tier='early' AND activated_at IS NOT NULL").fetchone()[0]
            if n >= config.early_bird_limit():   # carrera: se respeta el precio early igualmente
                log.warning("early bird por encima del limite (usuario %s, sub %s)", uid, sub_id)
        _upsert(c, sub_id, uid, customer, price, tier, status)
        if tipo != "checkout.session.completed" or periodo[0]:
            _guardar_periodo(sub_id, *periodo, c=c)
        if importe is not None:
            c.execute("UPDATE subscriptions SET importe_cent=? WHERE stripe_subscription_id=?", (int(importe), sub_id)); c.commit()
        _anotar_prueba(c, uid, status)
        try:
            from core import avisos
            avisos.tras_webhook(c, uid, sub_id, status, antes_status, antes_cancela,
                                bool(periodo[1]) if tipo != "checkout.session.completed" else False,
                                periodo[0], tipo)
        except Exception as e:  # noqa: BLE001  (el aviso nunca rompe el webhook)
            log.warning("aviso de suscripción: %s", type(e).__name__)
    finally:
        c.close()
    return {"ok": tipo, "usuario_id": uid, "status": status}
