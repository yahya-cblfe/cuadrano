"""Subidas a mano (POST /v1/invoices/upload): qué se acepta, nombres seguros y los límites por mes, por hora y por lote.
Antes vivía en ui/upload.py (app Streamlit). El pipeline cuenta además todas las facturas del mes (core.pipeline.FACTURAS_MES)."""
import hashlib
import re
import time
from datetime import datetime

ALLOWED = {"pdf", "jpg", "jpeg", "png", "tiff", "tif", "heic", "webp", "xlsx", "xls", "csv", "ods", "docx", "odt", "xml"}
MAX_BYTES = 15 * 1024 * 1024
LIMITE_MES = {"free": 10, "pro": 1000, "premium": 3000}   # subidas a mano por mes (Gratis = página de precios; Pro/Premium = uso razonable)
MAX_LOTE, MAX_LOTE_BYTES, MAX_HORA = 50, 150 * 1024 * 1024, 200   # archivos por lote, bytes por lote, archivos por hora
_SCHEMA = "CREATE TABLE IF NOT EXISTS subidas (cliente_id INTEGER NOT NULL, ts REAL NOT NULL, n INTEGER NOT NULL)"


def safe_name(name: str) -> str:
    """Solo el nombre (sin carpetas, sin «..»), sin caracteres raros."""
    base = re.split(r"[\\/]", name or "")[-1].strip().lstrip(".")
    base = re.sub(r"[^\w.\- ]", "_", base)[:150]
    return base or "archivo"


def accepted(name: str, size: int) -> bool:
    n = safe_name(name)
    ext = n.rsplit(".", 1)[-1].lower() if "." in n else ""
    return ext in ALLOWED and 0 < size <= MAX_BYTES


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tabla(con) -> None:
    from core import esquema
    if not esquema.LISTO: con.execute(_SCHEMA)   # la API la crea al arrancar (core.esquema)


def _uso(cid: int) -> tuple[int, int]:
    """(archivos subidos este mes, archivos en la última hora) de la cuenta."""
    from core import uso
    from core.pipeline import db
    con = db()
    try:
        _tabla(con)
        mes = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        m = con.execute("SELECT COALESCE(SUM(n),0) FROM subidas WHERE cliente_id=? AND ts>=?", (int(cid), mes)).fetchone()[0]
        h = con.execute("SELECT COALESCE(SUM(n),0) FROM subidas WHERE cliente_id=? AND ts>=?", (int(cid), time.time() - 3600)).fetchone()[0]
        m = max(int(m or 0), int(uso.leer(con, cid, time.strftime("%Y-%m"))["subidas"]))   # o por NIF, si es más
    finally:
        con.close()
    return int(m or 0), int(h or 0)


def _registrar(cid: int, n: int) -> None:
    from core import uso
    from core.pipeline import db
    con = db()
    try:
        _tabla(con)
        con.execute("INSERT INTO subidas (cliente_id, ts, n) VALUES (?,?,?)", (int(cid), time.time(), int(n))); con.commit()
        uso.sumar(con, cid, time.strftime("%Y-%m"), subidas=int(n))   # y por NIF: no se reinicia al borrar la cuenta
    finally:
        con.close()


def cupo(cid: int, plan: str) -> tuple[int, int, int, str | None]:
    """(archivos que caben en el próximo lote, usados este mes, límite del mes, motivo cuando no caben todos)."""
    lim = LIMITE_MES.get(plan, LIMITE_MES["free"])
    mes, hora = _uso(cid)
    libres = min(MAX_LOTE, max(0, lim - mes), max(0, MAX_HORA - hora))
    if lim - mes <= 0:
        why = f"Has llegado al límite de {lim} subidas de este mes{' del plan Gratis: pasa a Pro para subir más' if plan == 'free' else ''}."
    elif MAX_HORA - hora <= 0:
        why = "Has subido muchos archivos en la última hora. Espera un poco y vuelve a intentarlo."
    else:
        why = None
    return libres, mes, lim, why
