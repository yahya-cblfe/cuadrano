"""Plan (API v1): plazas de la oferta de fundadores (pública) y Stripe (Checkout y portal de cliente)."""
from starlette.responses import JSONResponse

import config
from api.base import ApiError, db_path, ruta


@ruta(sesion=False)
def oferta(request, _u, _b):
    from core import billing
    total = config.early_bird_limit()
    libres = billing.plazas_restantes(db=db_path())
    return JSONResponse({"taken": max(0, total - libres), "total": total}, headers={"Cache-Control": "public, max-age=60"})


@ruta(escribe=True)
def checkout(request, u, b):
    from core import billing
    if b.get("plan") != "pro" or b.get("period") not in ("mes", "año"):
        raise ApiError(400, "invalid_plan", "Elige el plan Pro, mensual o anual.")
    app = config.api_app_url()
    try:
        url = billing.crear_checkout(u["id"], "month" if b["period"] == "mes" else "year", success_url=f"{app}/ajustes?checkout=ok#plan",
                                     cancel_url=f"{app}/ajustes?checkout=cancel#plan", db=db_path())
    except RuntimeError:
        raise ApiError(503, "payments_unavailable", "Los pagos estarán disponibles pronto.") from None
    return {"url": url}


@ruta(escribe=True)
def portal(request, u, _b):
    from core import billing
    try: url = billing.crear_portal(u["id"], return_url=f"{config.api_app_url()}/ajustes", db=db_path())
    except RuntimeError: raise ApiError(503, "payments_unavailable", "Los pagos estarán disponibles pronto.") from None
    if not url: raise ApiError(409, "no_subscription", SIN_SUSCRIPCION)
    return {"url": url}


SIN_SUSCRIPCION = "Todavía no tienes ninguna suscripción."


@ruta(escribe=True)
def cancelar(request, u, _b):
    from core import billing
    try: fin = billing.cancelar(u["id"], db=db_path())
    except RuntimeError: raise ApiError(503, "payments_unavailable", "Los pagos estarán disponibles pronto.") from None
    if fin is None: raise ApiError(409, "no_subscription", SIN_SUSCRIPCION)
    return {"ok": True, "endsAt": fin or None}


@ruta(escribe=True)
def reactivar(request, u, _b):
    """POST /billing/reactivate: deshace la cancelación antes de que acabe el periodo pagado."""
    from core import billing
    try: fin = billing.reactivar(u["id"], db=db_path())
    except RuntimeError: raise ApiError(503, "payments_unavailable", "Los pagos estarán disponibles pronto.") from None
    if fin is None: raise ApiError(409, "no_subscription", "Tu suscripción ya terminó: puedes volver a Pro desde «Pasar a Pro».")
    return {"ok": True, "renewsAt": fin or None}


@ruta(escribe=True)
def cambiar_plan(request, u, b):
    from core import billing
    if b.get("period") not in ("month", "year"): raise ApiError(400, "invalid_period", "Elige mensual o anual.")
    try: ok = billing.cambiar_periodo(u["id"], b["period"], db=db_path())
    except RuntimeError: raise ApiError(503, "payments_unavailable", "Los pagos estarán disponibles pronto.") from None
    if not ok: raise ApiError(409, "no_subscription", SIN_SUSCRIPCION)
    return {"ok": True}


@ruta(escribe=True)
def descartar_pendiente(request, u, _b):
    """El usuario no quiere pagar ahora: se olvida el plan elegido al darse de alta (sigue en su plan)."""
    from core import auth
    auth.descartar_checkout_pendiente(u["id"], db=db_path())
    return {"ok": True, "checkout_pendiente": None}


@ruta()
def precios(request, u, _b):
    """Precios de Pro para esta cuenta ahora (IVA incluido, euros): fundador (early bird) mientras queden plazas, si no estándar.
    Usa billing.precio_para (el mismo tier que cobrará Stripe); no expone IDs de Stripe."""
    from core import billing
    from core.sitio import EARLY, STD
    libres = billing.plazas_restantes(db=db_path())
    try: fundador = billing.precio_para("month", db=db_path())[1] == "early"
    except Exception: fundador = libres > 0  # noqa: BLE001
    mes, anio = EARLY if fundador else STD
    return {"mes": mes, "año": anio, "fundador": fundador, "plazas_restantes": libres,
            "normal_mes": STD[0], "normal_año": STD[1]}
