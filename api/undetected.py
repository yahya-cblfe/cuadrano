"""Bandeja No detectadas: GET /v1/undetected, POST .../restore, DELETE .../{id}.

Eliminar solo quita la copia de Cuadrano (la fila y los bytes en .nd). No borra
nada del Gmail ni del Drive del usuario. Restaurar relee esa copia; si el
pipeline todavía no acepta forzar=True, se conserva.
"""
from api.base import ApiError, ruta, texto


_ORIGENES = ("drive", "gmail", "telegram", "upload", "email")


@ruta()
def lista(request, u, _b):
    """GET /undetected: sin limit, la lista entera (como antes); con limit (1-200) y cursor, una página
    {items, total, next, bySource, byReason}. Filtros: source, reason (código), q (nombre del archivo)."""
    from core.no_detectadas import listar, pagina
    p = request.query_params
    source = p.get("source") or None
    if source and source not in _ORIGENES:
        raise ApiError(400, "invalid_source", "Origen no válido: drive, gmail, telegram, upload o email.")
    if "limit" not in p and "cursor" not in p:
        return listar(u["cliente_id"], source)
    try:
        limit = int(p.get("limit") or 50); desde = int(p.get("cursor") or 0)
    except ValueError:
        raise ApiError(400, "invalid_limit", "Página no válida.") from None
    if not (1 <= limit <= 200 and desde >= 0):
        raise ApiError(400, "invalid_limit", "Página no válida.")
    return pagina(u["cliente_id"], source, limit=limit, offset=desde, motivo=p.get("reason") or None, q=texto(p.get("q"), 100) or None)


@ruta()
def contar(request, u, _b):
    """GET /undetected/count -> {total, bySource}: el número de la pestaña sin traer la lista."""
    from core.no_detectadas import contar as n
    return n(u["cliente_id"])


@ruta()
def estado(request, u, _b):
    """GET /undetected/{id} -> estado de su restauración (restoring | done | failed | none)."""
    from core.no_detectadas import ErrorBin, estado_restauracion
    try:
        return estado_restauracion(u["cliente_id"], request.path_params["id"])
    except ErrorBin as e:
        raise ApiError(e.status, e.code, e.message_es) from None


@ruta(escribe=True)
def restaurar(request, u, _b):
    """POST /undetected/{id}/restore: responde al momento ({ok, state: 'restoring'}) y lee el documento en segundo plano;
    la app sigue el estado con GET /undetected/{id} (o lo ve en la lista)."""
    from core.no_detectadas import ErrorBin, iniciar_restauracion
    try:
        return iniciar_restauracion(u["cliente_id"], request.path_params["id"])
    except ErrorBin as e:
        raise ApiError(e.status, e.code, e.message_es) from None


@ruta(escribe=True)
def vaciar(request, u, _b):
    """DELETE /undetected: «Vaciar lista» en una petición (antes, una por archivo). Devuelve {ok, deleted}."""
    from core.no_detectadas import vaciar as v
    return {"ok": True, "deleted": v(u["cliente_id"])}


@ruta(escribe=True)
def borrar(request, u, _b):
    from core.no_detectadas import borrar as quitar
    if not quitar(u["cliente_id"], request.path_params["id"]):
        raise ApiError(404, "not_found", "No encontramos ese documento.")
    return None
