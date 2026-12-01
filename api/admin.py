"""Solo administradores (correos en ADMIN_EMAILS, separados por comas; vacío = nadie): coste de la IA por documento."""
import os
import re
import time

from api.base import ApiError, ruta


def es_admin(u) -> bool:
    lista = {x.strip().lower() for x in (os.getenv("ADMIN_EMAILS") or "").split(",") if x.strip()}
    return bool(u and str(u.get("email") or "").strip().lower() in lista)


@ruta()
def ia_coste(request, u, _b):
    """GET /v1/admin/ia-coste?mes=AAAA-MM&cliente=ID -> coste por resultado, motivo, extensión, fuente y cuenta."""
    if not es_admin(u): raise ApiError(403, "forbidden", "Solo para administradores.")
    mes = request.query_params.get("mes") or time.strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", mes): raise ApiError(400, "bad_month", "Mes no válido (AAAA-MM).")
    cli = request.query_params.get("cliente")
    if cli is not None and not cli.isdigit(): raise ApiError(400, "bad_client", "Cliente no válido.")
    from core import ia_documentos
    from core.pipeline import db
    c = db()
    try: return ia_documentos.resumen(c, mes, int(cli) if cli else None)
    finally: c.close()


@ruta(escribe=True)
def deducible_guardar(request, u, b):
    """PUT /admin/deducible: crea o cambia una regla (categoría, nivel, motivo, palabras). Sin despliegue."""
    from core.deducible import NIVELES, guardar
    from core.pipeline import db
    if not es_admin(u): raise ApiError(403, "forbidden", "Solo para administradores.")
    cat = str(b.get("categoria") or "").strip()
    nivel = str(b.get("nivel") or "").strip()
    motivo = str(b.get("motivo") or "").strip()
    palabras = str(b.get("palabras") or "").strip()
    if not cat or len(cat) > 80: raise ApiError(400, "invalid_rule", "Indica la categoría.")
    if nivel not in NIVELES: raise ApiError(400, "invalid_rule", "El nivel es deducible, 50 o no.")
    if not motivo or len(motivo) > 240: raise ApiError(400, "invalid_rule", "Indica el motivo, en una línea.")
    if len(palabras) > 500: raise ApiError(400, "invalid_rule", "Demasiadas palabras.")
    try: orden = int(b.get("orden") or 0)
    except (TypeError, ValueError): raise ApiError(400, "invalid_rule", "El orden no es válido.") from None
    activa = 0 if b.get("activa") in (0, False, "0") else 1
    c = db()
    try: return guardar(c, cat, nivel, motivo, palabras, orden, activa)
    finally: c.close()
