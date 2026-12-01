"""Lecturas de facturas para la API en SQL: filtros, búsqueda, orden y paginación en la base de datos, y solo se trae la
página pedida (o la fila pedida). Antes, cada página y cada factura suelta cargaban todas las facturas de la cuenta
(core.datos.load_client) y se filtraba en pandas, y la app pedía todas las páginas una detrás de otra.

El estado (descartada / por_revisar / confirmada) es el mismo que api.facturas.estado y core.datos.pending, escrito en SQL.
La búsqueda mira el texto del propio documento (factura_textos, guardado al leerlo: capa de texto del PDF o transcripción
de la foto) además de los campos leídos, así un error de la IA no esconde una factura; los NIF se comparan normalizados."""
import re
import unicodedata

import pandas as pd

CONF_MIN = 0.85   # = core.datos.CONF_MIN
_CONF = "(CASE WHEN confianza > 1 THEN confianza / 100.0 ELSE confianza END)"
_DESC = "COALESCE(tipo,'') IN ('descartar','no_factura','duplicada')"
_REV = (f"(COALESCE(revisada,0)=0 AND (COALESCE(tipo,'')='revisar' OR COALESCE(cuadra,0)=0 "
        f"OR (confianza IS NOT NULL AND {_CONF} < {CONF_MIN})))")
ESTADO = {"descartada": _DESC, "por_revisar": f"(NOT {_DESC} AND {_REV})", "confirmada": f"(NOT {_DESC} AND NOT {_REV})"}
ORDEN = {"date_desc": "(fecha IS NULL), fecha DESC, rowid DESC", "date_asc": "(fecha IS NULL), fecha ASC, rowid ASC",
         "amount_desc": "total DESC, fecha DESC, rowid DESC", "amount_asc": "total ASC, fecha DESC, rowid DESC",
         # número de factura en orden natural sin regex (SQLite y Postgres): primero por longitud, así «9» va antes que «10»
         "number_asc": "(TRIM(COALESCE(numero,''))=''), LENGTH(TRIM(numero)), TRIM(numero), fecha ASC, rowid ASC",
         "number_desc": "(TRIM(COALESCE(numero,''))=''), LENGTH(TRIM(numero)) DESC, TRIM(numero) DESC, fecha DESC, rowid DESC"}
MAX_PAGINA = 200
_NIF_SQL = "UPPER(REPLACE(REPLACE(REPLACE(COALESCE({c},''),'-',''),' ',''),'.',''))"


def normalizar(s) -> str:
    """Mayúsculas, sin tildes y con un espacio entre palabras: «Jardinería  Ribera, S.L.» -> «JARDINERIA RIBERA S L»."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return " ".join(re.findall(r"[A-Z0-9]+", s))


def compacto(s) -> str:
    """Solo letras y cifras: «B-12.345.674» y «ES B12345674» -> «B12345674» / «ESB12345674» (para NIF y números)."""
    return re.sub(r"[^A-Z0-9]", "", normalizar(s).replace(" ", ""))


def _es_codigo(q: str) -> bool:
    """¿Parece un NIF o un número de factura (letras y cifras, al menos una cifra y 4 caracteres)?"""
    c = compacto(q)
    return len(c) >= 4 and any(ch.isdigit() for ch in c)


def _filtro_busqueda(q: str) -> tuple[str, list]:
    """WHERE de la búsqueda: cada palabra debe salir en el texto del documento o en los campos (nombre, número); si parece
    un código (NIF, número), también en su forma compacta, y un NIF con o sin «ES» delante."""
    partes, params = [], []
    campos = "UPPER(COALESCE(emisor_nombre,'') || ' ' || COALESCE(receptor_nombre,'') || ' ' || COALESCE(numero,''))"
    for w in normalizar(q).split()[:8]:
        partes.append(f"({campos} LIKE ? OR EXISTS (SELECT 1 FROM factura_textos x WHERE x.cliente_id=facturas.cliente_id "
                      f"AND x.factura_rowid=facturas.rowid AND x.texto LIKE ?))")
        params += [f"%{w}%", f"%{w}%"]
    if _es_codigo(q):
        c = compacto(q)
        c = c[2:] if c.startswith("ES") and len(c) > 9 else c
        cod = (f"({_NIF_SQL.format(c='emisor_nif')} LIKE ? OR {_NIF_SQL.format(c='receptor_nif')} LIKE ? "
               f"OR {_NIF_SQL.format(c='numero')} LIKE ? OR EXISTS (SELECT 1 FROM factura_textos x WHERE "
               f"x.cliente_id=facturas.cliente_id AND x.factura_rowid=facturas.rowid AND x.compacto LIKE ?))")
        params_c = [f"%{c}%"] * 4
        if partes:   # «B12345674» o «F-2026/12»: vale como código aunque las palabras sueltas no casen
            return f"(({' AND '.join(partes)}) OR {cod})", params + params_c
        return cod, params_c
    return (" AND ".join(partes) or "1=1"), params


def where(cid: int, status: str | None = None, kind: str | None = None, desde: str | None = None, hasta: str | None = None,
          year: int | None = None, quarter: int | None = None, q: str | None = None) -> tuple[str, list]:
    w, p = ["cliente_id=?"], [int(cid)]
    w.append(ESTADO[status] if status else f"NOT {_DESC}")
    if kind: w.append("tipo='ingreso'" if kind == "ingreso" else "COALESCE(tipo,'')<>'ingreso'")
    if desde: w.append("SUBSTR(fecha,1,10) >= ?"); p.append(desde)
    if hasta: w.append("SUBSTR(fecha,1,10) <= ?"); p.append(hasta)
    if year: w.append("anio=?"); p.append(int(year))
    if quarter: w.append("trimestre=?"); p.append(int(quarter))
    if q and q.strip():
        s, ps = _filtro_busqueda(q); w.append(s); p += ps
    return " AND ".join(w), p


def normalizar_filas(t: pd.DataFrame) -> pd.DataFrame:
    """Las mismas columnas derivadas que core.datos.load_client (cuadra, revisada, irpf, lowconf)."""
    from core.datos import normalizar_facturas
    return normalizar_facturas(t)


def pagina(c, cid: int, sort: str = "date_desc", limit: int = 50, offset: int = 0, **filtros) -> tuple[pd.DataFrame, int]:
    """(filas de la página, total que cumple los filtros). Dos consultas: COUNT y la página (LIMIT/OFFSET)."""
    w, p = where(cid, **filtros)
    total = int(c.execute(f"SELECT COUNT(*) FROM facturas WHERE {w}", tuple(p)).fetchone()[0])
    if not total or offset >= total: return normalizar_filas(_vacia(c)), total
    t = pd.read_sql(f"SELECT rowid AS rid, * FROM facturas WHERE {w} ORDER BY {ORDEN.get(sort, ORDEN['date_desc'])} LIMIT ? OFFSET ?",
                    c, params=tuple(p + [int(limit), int(offset)]))
    return normalizar_filas(t), total


def _vacia(c) -> pd.DataFrame:
    return pd.read_sql("SELECT rowid AS rid, * FROM facturas WHERE 1=0", c)


def una(c, cid: int, rid: int) -> pd.Series | None:
    t = pd.read_sql("SELECT rowid AS rid, * FROM facturas WHERE rowid=? AND cliente_id=?", c, params=(int(rid), int(cid)))
    return None if t.empty else normalizar_filas(t).iloc[0]


def periodos(c, cid: int) -> list[dict]:
    """Trimestres con facturas (no descartadas), del más reciente al más antiguo: [{year, q, n}]."""
    filas = c.execute(f"SELECT anio, trimestre, COUNT(*) FROM facturas WHERE cliente_id=? AND NOT {_DESC} AND anio IS NOT NULL "
                      "AND trimestre IS NOT NULL GROUP BY anio, trimestre ORDER BY anio DESC, trimestre DESC", (int(cid),)).fetchall()
    return [{"year": int(a), "q": int(t), "n": int(n)} for a, t, n in filas]


def contar(c, cid: int, status: str) -> int:
    return int(c.execute(f"SELECT COUNT(*) FROM facturas WHERE cliente_id=? AND {ESTADO[status]}", (int(cid),)).fetchone()[0])
