"""Terceros de un cliente: proveedores (gastos) y clientes (ingresos).

Solo entran facturas confirmadas: tipo ingreso o gasto, que cuadran o el usuario
revisó, y que no están en baja confianza (misma regla que core.datos.approved, umbral
0.85). Fuera quedan revisiones, descartes, duplicados y lo que no es factura.

Agrupación:
- NIF válido (core.nif): una fila por NIF, aunque el nombre cambie. El nombre que
  se enseña es la grafía más repetida; a igualdad, la de la factura más reciente.
- Si el NIF no es válido, la clave es el nombre normalizado: minúsculas, sin
  acentos, sin puntuación y sin las formas S.A., S.L. y SLU.
- Un NIF mal leído (tiene forma de NIF pero no cuadra el control) con el mismo
  nombre normalizado que una fila de NIF válido se funde en esa fila y la deja
  con nifValid false. El NIF que se enseña sigue siendo el válido. Si el mismo
  nombre encaja con dos NIF válidos distintos, no se funde.

La clave (`gasto.nif-B12345674` o `gasto.nom-acme`) es estable y la reutilizan
los recordatorios. Sirve en SQLite y en Postgres: los `?` los reescribe PgConn.
"""
import os
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime

import config
from core.db import PgConn, connect
from core.motor import nif_mal_leido
from core.nif import normalizar as normalizar_nif
from core.nif import valido as nif_valido

CONF_MIN = 0.85  # igual que core.datos.CONF_MIN: por debajo, y sin revisar, no cuenta
KINDS = ("ingreso", "gasto")
_SLU = re.compile(r"\bs\s*\.?\s*l\s*\.?\s*u\s*\.?\b")
_SA = re.compile(r"\bs\s*\.?\s*a\s*\.?\b")
_SL = re.compile(r"\bs\s*\.?\s*l\s*\.?\b")
_LISTO = set()


def _conectar():
    return connect(os.getenv("FACTURAS_DB") or config.DB_PATH)


def _marca(c) -> tuple:
    if isinstance(c, PgConn):
        return ("pg", c._url)
    fila = c.execute("PRAGMA database_list").fetchone()
    return ("sqlite", fila[2] if fila and len(fila) > 2 else "")


def tabla(c) -> None:
    """No hay tabla propia: el resumen se calcula sobre facturas. Existe para el mismo gancho de arranque."""
    _LISTO.add(_marca(c))


def normalizar_nombre(x) -> str:
    """Minúsculas, sin acentos, sin puntuación y sin S.A. / S.L. / SLU."""
    s = unicodedata.normalize("NFKD", str(x or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    for patron in (_SLU, _SA, _SL):
        s = patron.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def _slug(nombre_norm: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", nombre_norm).strip("-")
    if not base:
        return "sin-nombre"
    if len(base) <= 80:
        return base
    import hashlib
    return base[:70] + "-" + hashlib.sha256(nombre_norm.encode()).hexdigest()[:8]


def _parse_fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    if not s or s.upper() in ("NONE", "NAN", "NAT", "NULL"):
        return None
    s = s[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _cota(v):
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    f = _parse_fecha(v)
    if f is None:
        raise ValueError("fecha")
    return f


def _dinero(x) -> float:
    try:
        v = float(x or 0)
    except (TypeError, ValueError):
        return 0.0
    if v != v:  # NaN
        return 0.0
    return v


def _flag(x) -> bool:
    try:
        return int(x or 0) != 0
    except (TypeError, ValueError):
        return bool(x)


def confirmada(tipo, cuadra, revisada, confianza, kind) -> bool:
    """True si la fila cuenta: el tipo pedido, y la regla de core.datos.approved."""
    if str(tipo or "") != kind or kind not in KINDS:
        return False
    revisada_ok = _flag(revisada)
    if not (_flag(cuadra) or revisada_ok):
        return False
    if revisada_ok or confianza is None:
        return True
    s = str(confianza).strip()
    if s.upper() in ("", "NONE", "NAN", "NULL", "NAT"):
        return True
    try:
        conf = float(confianza)
    except (TypeError, ValueError):
        return True
    if conf != conf:  # NaN
        return True
    if conf > 1:
        conf /= 100.0
    return conf >= CONF_MIN


def _identidad(nombre, nif_raw) -> dict:
    nif = normalizar_nif(nif_raw)
    valido = bool(nif) and nif_valido(nif)
    mal = bool(nif) and not valido and nif_mal_leido(nif_raw)
    limpio = str(nombre or "").strip()
    return {
        "nombre": limpio,
        "nif": nif,
        "valido": valido,
        "mal": mal,
        "nombre_norm": normalizar_nombre(limpio),
    }


def _en_rango(fecha, desde, hasta) -> bool:
    if desde is None and hasta is None:
        return True
    if fecha is None:
        return False
    if desde is not None and fecha < desde:
        return False
    if hasta is not None and fecha > hasta:
        return False
    return True


def cargar_confirmadas(cliente_id, kind=None, desde=None, hasta=None) -> list[dict]:
    """Facturas confirmadas del cliente. kind None devuelve ingresos y gastos."""
    if kind is not None and kind not in KINDS:
        raise ValueError("kind")
    desde, hasta = _cota(desde), _cota(hasta)
    c = _conectar()
    try:
        filas = c.execute(
            "SELECT tipo, emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, total, fecha, "
            "cuadra, revisada, confianza FROM facturas WHERE cliente_id=? AND tipo IN ('ingreso', 'gasto')",
            (int(cliente_id),),
        ).fetchall()
    finally:
        c.close()
    salida = []
    for tipo, emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, total, fecha, cuadra, revisada, confianza in filas:
        if kind is not None and tipo != kind:
            continue
        if not confirmada(tipo, cuadra, revisada, confianza, tipo):
            continue
        if tipo == "ingreso":
            nombre, nif_raw = receptor_nombre, receptor_nif
        else:
            nombre, nif_raw = emisor_nombre, emisor_nif
        fecha_d = _parse_fecha(fecha)
        if not _en_rango(fecha_d, desde, hasta):
            continue
        item = _identidad(nombre, nif_raw)
        item.update(kind=tipo, total=_dinero(total), fecha=fecha_d,
                    fecha_txt=fecha_d.isoformat() if fecha_d else "")
        salida.append(item)
    return salida


def _grupo():
    return {"nombres": [], "nombres_norm": set(), "nifs": [], "invoices": [], "total": 0.0, "last": "", "nif": None}


def _sumar(g, fac):
    g["nombres"].append((fac["nombre"], fac["fecha_txt"]))
    if fac["nombre_norm"]:
        g["nombres_norm"].add(fac["nombre_norm"])
    if fac["nif"]:
        g["nifs"].append(fac["nif"])
    g["invoices"].append({"fecha": fac["fecha"], "total": fac["total"]})
    g["total"] += fac["total"]
    if fac["fecha_txt"] > g["last"]:
        g["last"] = fac["fecha_txt"]


def _grafia(pares) -> str:
    fechas = defaultdict(list)
    for nombre, fecha in pares:
        nombre = (nombre or "").strip()
        if nombre:
            fechas[nombre].append(fecha or "")
    if not fechas:
        return ""
    return max(fechas, key=lambda n: (len(fechas[n]), max(fechas[n]), n))


def _nif_mas_visto(nifs) -> str | None:
    if not nifs:
        return None
    cuenta = defaultdict(int)
    for n in nifs:
        cuenta[n] += 1
    return max(cuenta, key=lambda n: (cuenta[n], n))


def agrupar(kind: str, facturas: list[dict]) -> list[dict]:
    """Una fila por tercero. Conserva `invoices` para la cadencia; listar() lo quita."""
    if kind not in KINDS:
        raise ValueError("kind")
    validos = {}
    for fac in facturas:
        if not fac["valido"]:
            continue
        g = validos.get(fac["nif"])
        if g is None:
            g = validos[fac["nif"]] = _grupo()
            g["nif"] = fac["nif"]
        _sumar(g, fac)
    por_nombre = {}
    for fac in facturas:
        if fac["valido"]:
            continue
        destino = None
        if fac["mal"] and fac["nombre_norm"]:
            encajan = [nif for nif, g in validos.items() if fac["nombre_norm"] in g["nombres_norm"]]
            if len(encajan) == 1:
                destino = validos[encajan[0]]
        if destino is None:
            clave = fac["nombre_norm"]
            destino = por_nombre.get(clave)
            if destino is None:
                destino = por_nombre[clave] = _grupo()
        _sumar(destino, fac)
    salida = []
    for g in validos.values():
        fundido = any(n != g["nif"] for n in g["nifs"])
        salida.append(_fila(kind, g, f"{kind}.nif-{g['nif']}", g["nif"], not fundido))
    for g in por_nombre.values():
        nif = _nif_mas_visto(g["nifs"])
        norm = next(iter(g["nombres_norm"]), "")
        salida.append(_fila(kind, g, f"{kind}.nom-{_slug(norm)}", nif, False))
    salida.sort(key=lambda r: (-r["total"], (r["name"] or "").casefold(), r["key"]))
    return salida


def _fila(kind, g, key, nif, nif_valid) -> dict:
    return {
        "key": key,
        "name": _grafia(g["nombres"]),
        "nif": nif,
        "count": len(g["invoices"]),
        "total": round(g["total"], 2),
        "lastDate": g["last"] or None,
        "nifValid": bool(nif_valid and nif),
        "kind": kind,
        "invoices": g["invoices"],
    }


def _coincide(q, fila) -> bool:
    q = str(q or "").strip()
    if not q:
        return True
    nq = normalizar_nombre(q)
    if nq and nq in normalizar_nombre(fila["name"]):
        return True
    compacto = re.sub(r"[^A-Za-z0-9]", "", q).upper()
    return bool(compacto and fila.get("nif") and compacto in fila["nif"])


def listar(cliente_id, kind, desde=None, hasta=None, q=None) -> list[dict]:
    """Filas para GET /v1/counterparts, de mayor total a menor."""
    kind = str(kind or "").strip().lower()
    if kind not in KINDS:
        raise ValueError("kind")
    filas = agrupar(kind, cargar_confirmadas(cliente_id, kind, desde, hasta))
    if q:
        filas = [f for f in filas if _coincide(q, f)]
    for f in filas:
        f.pop("invoices", None)
        f.pop("kind", None)
    return filas
