"""Recordatorios: la factura recurrente que ya debería haber llegado.

Misma identidad de tercero que core.proveedores (ingresos y gastos por separado).
Hace falta una serie de al menos 3 facturas confirmadas, con huecos de 1, 2 o 3
periodos (±7 días) y todos los importes dentro del ±15 % de la media.

Solo se avisa cuando el siguiente periodo ya superó la gracia: 10 días si es
mensual, 20 si es trimestral y 30 si es anual. La comparación es estricta: el
día 10 de una mensual todavía no sale.

Regla de cobertura (`fecha` es la fecha del documento, no la de llegada): el
aviso es el periodo inmediatamente posterior a la factura más tardía de ese
tercero. Un hueco anterior no se avisa si hay una factura con fecha posterior:
esa factura cubre el hueco porque la serie sigue (una mensual de enero a julio
sin abril avisa de agosto, no de abril). Si al avanzar el periodo cae a ±7 días
de alguna factura, esa factura es la de ese periodo y no se avisa. Un periodo
descartado (clave, periodo) se salta y se mira el siguiente; si ese todavía no
ha pasado la gracia, no se avisa nada. have_it, ignore y none_this_period
(«este mes no hay») ocultan solo ese periodo: el siguiente vuelve a salir.

Los descartes viven en recordatorios_descartados (cliente_id, key, period,
action, created_at). La tabla se crea al usar el módulo, igual que escaneos_estado.
"""
import os
import statistics
from calendar import monthrange
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import config
from core.db import PgConn, connect
from core.proveedores import agrupar, cargar_confirmadas

_PERIODOS = {
    "mensual": {"dias": 30, "meses": 1, "gracia": 10},
    "trimestral": {"dias": 91, "meses": 3, "gracia": 20},
    "anual": {"dias": 365, "meses": 12, "gracia": 30},
}
_TOLERANCIA_DIAS = 7
_N_MAX = 3
_TOLERANCIA_IMPORTE = 0.15
_MIN = 3
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
_ACCIONES = ("have_it", "ignore", "none_this_period")
_LISTO = set()


def _conectar():
    return connect(os.getenv("FACTURAS_DB") or config.DB_PATH)


def _marca(c) -> tuple:
    if isinstance(c, PgConn):
        return ("pg", c._url)
    fila = c.execute("PRAGMA database_list").fetchone()
    return ("sqlite", fila[2] if fila and len(fila) > 2 else "")


def tabla(c) -> None:
    """CREATE TABLE IF NOT EXISTS. Idempotente; una vez por base en este proceso."""
    marca = _marca(c)
    if marca in _LISTO:
        return
    c.execute(
        """CREATE TABLE IF NOT EXISTS recordatorios_descartados (
            cliente_id INTEGER NOT NULL,
            "key" TEXT NOT NULL,
            period TEXT NOT NULL,
            action TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (cliente_id, "key", period)
        )"""
    )
    c.execute("CREATE INDEX IF NOT EXISTS idx_recordatorios_cliente ON recordatorios_descartados (cliente_id)")
    c.commit()
    _LISTO.add(marca)


def _con():
    c = _conectar()
    try:
        tabla(c)
    except Exception:
        c.close()
        raise
    return c


def fecha_hoy() -> date:
    return datetime.now(ZoneInfo("Europe/Madrid")).date()


def _hoy(hoy) -> date:
    if hoy is None:
        return fecha_hoy()
    if isinstance(hoy, datetime):
        return hoy.date()
    if isinstance(hoy, date):
        return hoy
    if isinstance(hoy, str):
        return date.fromisoformat(hoy.strip()[:10])
    raise TypeError("hoy debe ser date, datetime o YYYY-MM-DD")


def _iso(dt: datetime | None = None) -> str:
    dt = dt or datetime.now(timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sumar_meses(d: date, meses: int) -> date:
    m0 = d.month - 1 + meses
    y, m = d.year + m0 // 12, m0 % 12 + 1
    return date(y, m, min(d.day, monthrange(y, m)[1]))


def _etiqueta(periodo: str, f: date) -> str:
    if periodo == "mensual":
        return f"{_MESES[f.month - 1]} {f.year}"
    if periodo == "trimestral":
        return f"{(f.month - 1) // 3 + 1}T {f.year}"
    return str(f.year)


def _periodo_de(fechas: list[date]) -> str | None:
    unicas = sorted(set(fechas))
    if len(unicas) < _MIN:
        return None
    huecos = [(unicas[i + 1] - unicas[i]).days for i in range(len(unicas) - 1)]
    if not huecos or any(h <= 0 for h in huecos):
        return None
    mediana = statistics.median(huecos)
    mejor, dist = None, None
    for nombre, p in _PERIODOS.items():
        nominal = p["dias"]
        if abs(mediana - nominal) > _TOLERANCIA_DIAS:
            continue
        if not all(any(abs(h - n * nominal) <= _TOLERANCIA_DIAS for n in range(1, _N_MAX + 1)) for h in huecos):
            continue
        d = abs(mediana - nominal)
        if dist is None or d < dist:
            mejor, dist = nombre, d
    return mejor


def _importes_ok(valores: list[float]) -> bool:
    """Todos dentro del ±15 % de la media (no de la mediana)."""
    if len(valores) < _MIN:
        return False
    media = sum(valores) / len(valores)
    limite = _TOLERANCIA_IMPORTE * abs(media)
    return all(abs(v - media) <= limite + 1e-9 for v in valores)


def descartados(cliente_id) -> set[tuple[str, str]]:
    c = _con()
    try:
        filas = c.execute(
            'SELECT "key", period FROM recordatorios_descartados WHERE cliente_id=?',
            (int(cliente_id),),
        ).fetchall()
    finally:
        c.close()
    return {(r[0], r[1]) for r in filas}


def descartar(cliente_id, key, period, action) -> None:
    """Guarda have_it, ignore o none_this_period para (cliente, clave, periodo). Repetir actualiza la acción.
    none_this_period («este mes no hay») oculta solo ese periodo; el siguiente vuelve a avisarse."""
    key = str(key or "").strip()
    period = str(period or "").strip()
    action = str(action or "").strip()
    if not key or len(key) > 120 or not period or len(period) > 40 or action not in _ACCIONES:
        raise ValueError("descartar")
    c = _con()
    try:
        c.execute(
            """INSERT INTO recordatorios_descartados (cliente_id, "key", period, action, created_at)
               VALUES (?,?,?,?,?)
               ON CONFLICT (cliente_id, "key", period)
               DO UPDATE SET action=excluded.action, created_at=excluded.created_at""",
            (int(cliente_id), key, period, action, _iso()),
        )
        c.commit()
    finally:
        c.close()


def _aviso(g: dict, dia: date, fuera: set[tuple[str, str]]) -> dict | None:
    fechas = [f["fecha"] for f in g["invoices"] if f["fecha"] is not None]
    importes = [f["total"] for f in g["invoices"] if f["fecha"] is not None]
    if len(fechas) < _MIN:
        return None
    periodo = _periodo_de(fechas)
    if not periodo or not _importes_ok(importes):
        return None
    ultima = max(fechas)
    meses = _PERIODOS[periodo]["meses"]
    gracia = _PERIODOS[periodo]["gracia"]
    media = round(sum(importes) / len(importes), 2)
    for paso in range(1, 37):
        esperada = _sumar_meses(ultima, paso * meses)
        # Una factura a ±7 días de esta fecha es la de ese periodo (la cubre).
        if any(abs((f - esperada).days) <= _TOLERANCIA_DIAS for f in fechas):
            continue
        etiqueta = _etiqueta(periodo, esperada)
        if (g["key"], etiqueta) in fuera:
            continue
        if (dia - esperada).days <= gracia:
            return None
        return {
            "key": g["key"],
            "name": g["name"],
            "nif": g["nif"],
            "cadence": periodo,
            "period": etiqueta,
            "expectedDate": esperada.isoformat(),
            "lastDate": ultima.isoformat(),
            "avgTotal": media,
        }
    return None


def listar(cliente_id, hoy=None) -> list[dict]:
    """Recordatorios vencidos del cliente, el más antiguo primero. Nunca los de otra cuenta."""
    dia = _hoy(hoy)
    fuera = descartados(int(cliente_id))
    facturas = cargar_confirmadas(int(cliente_id))
    salida = []
    for kind in ("gasto", "ingreso"):
        for g in agrupar(kind, [f for f in facturas if f["kind"] == kind]):
            aviso = _aviso(g, dia, fuera)
            if aviso:
                salida.append(aviso)
    salida.sort(key=lambda r: (r["expectedDate"], r["name"] or "", r["key"]))
    return salida
