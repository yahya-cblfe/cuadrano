"""Enlace de solo lectura para el gestor (core.gestor). El dueño lo crea y lo revoca en Ajustes;
quien tiene el enlace no necesita cuenta."""
from starlette.responses import Response

from api.base import ApiError, ip, ruta
from api.facturas import _periodo

_NO = "Este enlace no es válido o ha caducado."


def _db():
    from core.pipeline import db
    return db()


def _cid(request, que: str) -> int:
    from core import gestor
    token = request.path_params.get("token") or ""
    c = _db()
    try: cid = gestor.abrir(c, token, que, ip(request))
    finally: c.close()
    if not cid: raise ApiError(404, "not_found", _NO)
    return cid


@ruta()
def mio(request, u, _b):
    from core import gestor
    c = _db()
    try: return gestor.estado(c, u["cliente_id"])
    finally: c.close()


@ruta(escribe=True)
def crear_mio(request, u, _b):
    from core import gestor
    c = _db()
    try: return gestor.crear(c, u["cliente_id"])
    finally: c.close()


@ruta(escribe=True)
def revocar_mio(request, u, _b):
    from core import gestor
    c = _db()
    try: gestor.revocar(c, u["cliente_id"])
    finally: c.close()


@ruta()
def zip_mio(request, u, _b):
    from core import gestor
    y, q = _periodo(request)
    nombre = f'attachment; filename="cuadrano_{y}T{q}.zip"'
    return Response(gestor.zip_trimestre(u["cliente_id"], y, q), media_type="application/zip", headers={"Content-Disposition": nombre})


@ruta(sesion=False)
def ver(request, _u, _b):
    from core import gestor
    cid = _cid(request, "ver")
    y, q = _periodo(request)
    return gestor.vista(cid, y, q)


@ruta(sesion=False)
def libro(request, _u, _b):
    from core import gestor
    book = request.query_params.get("book")
    if book not in ("emitidas", "recibidas"):
        raise ApiError(400, "invalid_book", "El libro es emitidas o recibidas.")
    cid = _cid(request, "csv")
    y, q = _periodo(request)
    _, ok, _ = gestor._trimestre(cid, y, q)
    nombre = f'attachment; filename="libro_{book}.csv"'
    return Response(gestor.csv_libro(ok, book), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": nombre})


@ruta(sesion=False)
def zip_publico(request, _u, _b):
    from core import gestor
    cid = _cid(request, "zip")
    y, q = _periodo(request)
    nombre = f'attachment; filename="cuadrano_{y}T{q}.zip"'
    return Response(gestor.zip_trimestre(cid, y, q), media_type="application/zip", headers={"Content-Disposition": nombre})
