"""GET /v1/reminders y POST /v1/reminders/{key}/dismiss.

El recordatorio es la factura recurrente que ya toca y no ha llegado. Descartar
(have_it, ignore o none_this_period) vale solo para la cuenta de la sesión y para
ese periodo: el siguiente vuelve a salir. none_this_period es «este mes no hay».
"""
from api.base import ApiError, ruta, texto


@ruta()
def lista(request, u, _b):
    from core.recurrentes import listar
    return listar(u["cliente_id"])


@ruta(escribe=True)
def descartar(request, u, b):
    from core.recurrentes import descartar as guardar
    key = str(request.path_params.get("key") or "").strip()
    period = texto(b.get("period"), 40)
    action = texto(b.get("action"), 20)
    if not key or len(key) > 120:
        raise ApiError(400, "invalid_key", "Ese recordatorio no es válido.")
    if not period:
        raise ApiError(400, "invalid_period", "Indica el periodo del recordatorio.")
    if action not in ("have_it", "ignore", "none_this_period"):
        raise ApiError(400, "invalid_action", "La acción tiene que ser have_it (ya la tengo), ignore (ignorarla) o none_this_period (este mes no hay).")
    try:
        guardar(u["cliente_id"], key, period, action)
    except ValueError:
        raise ApiError(400, "invalid_key", "Ese recordatorio no es válido.") from None
    return {"ok": True}
