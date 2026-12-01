"""GET/PUT /v1/taxes/set-aside y GET /v1/taxes/deadlines.

Plan Pro, prueba de 14 días incluida: Gratis recibe 403 plan_required. Las cifras
salen de los mismos modelos que GET /taxes (core.datos y api.anuales), no de una copia.
"""
import math

from api.base import ApiError, ruta

PRO_MSG = "Apartar para impuestos y los avisos de plazos son del plan Pro."


def _exigir_pro(cid: int) -> None:
    from core import uso
    from core.google_oauth import es_pro
    from core.pipeline import db
    c = db()
    try:
        uso.empezar_prueba_si_toca(c, cid)
        if not es_pro(c, cid):
            raise ApiError(403, "plan_required", PRO_MSG)
    finally:
        c.close()


def _periodo(b: dict) -> tuple[int, int]:
    try:
        y, q = int(b.get("year")), int(b.get("q"))
    except (TypeError, ValueError):
        raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).") from None
    if not (2000 <= y <= 2100 and 1 <= q <= 4):
        raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).")
    return y, q


def _importe(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ApiError(400, "invalid_amount", "El importe apartado tiene que ser un número, 0 o más.")
    if not math.isfinite(float(v)) or float(v) < 0 or float(v) > 1_000_000_000:
        raise ApiError(400, "invalid_amount", "El importe apartado tiene que ser un número, 0 o más.")
    return round(float(v), 2)


def _guardado(c, cid: int, y: int, q: int) -> float:
    r = c.execute("SELECT amount FROM apartado WHERE cliente_id=? AND year=? AND q=?", (int(cid), int(y), int(q))).fetchone()
    return float(r[0]) if r else 0.0


@ruta()
def lista(request, u, _b):
    cid = u["cliente_id"]
    _exigir_pro(cid)
    from api import facturas
    from core.pipeline import db
    from core.plazos import quarter_item, trimestres_apartado
    dia = facturas.hoy()
    t = facturas._tabla(cid)
    c = db()
    try:
        quarters = [quarter_item(cid, y, q, est, t, _guardado(c, cid, y, q)) for y, q, est in trimestres_apartado(dia)]
    finally:
        c.close()
    return {"quarters": quarters}


@ruta(escribe=True)
def guardar(request, u, b):
    from datetime import datetime, timezone
    cid = u["cliente_id"]
    _exigir_pro(cid)
    y, q = _periodo(b)
    amount = _importe(b.get("amount"))
    from api import facturas
    from core.pipeline import db
    from core.plazos import quarter_item, trimestre_actual
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    c = db()
    try:
        c.execute("""INSERT INTO apartado (cliente_id, year, q, amount, updated_at) VALUES (?,?,?,?,?)
                     ON CONFLICT (cliente_id, year, q) DO UPDATE SET amount=excluded.amount, updated_at=excluded.updated_at""",
                  (int(cid), y, q, amount, ahora))
        c.commit()
    finally:
        c.close()
    y0, q0 = trimestre_actual(facturas.hoy())
    return quarter_item(cid, y, q, (y, q) == (y0, q0), apartado=amount)


@ruta()
def deadlines(request, u, _b):
    cid = u["cliente_id"]
    _exigir_pro(cid)
    from api import facturas
    from core.plazos import siguiente
    return {"next": siguiente(cid, facturas.hoy(), facturas._tabla(cid))}
