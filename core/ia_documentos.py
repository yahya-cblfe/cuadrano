"""Coste de la IA por documento (ia_documentos): una fila por documento que pasa por core.pipeline.procesar, con lo que
costó (llamadas, tokens, €) y en qué acabó (factura / revisar / no_detectada + código del motivo) y en qué etapa se
decidió ('prefiltro' = sin IA, 'ia' = después de leerlo con la IA). Para ver qué fuentes y qué tipos de fichero se
gastan la IA en basura (resumen() -> GET /v1/admin/ia-coste). Apuntar nunca rompe el escaneo. SQLite y Postgres."""
import contextvars
import time
from contextlib import contextmanager

TABLA = """CREATE TABLE IF NOT EXISTS ia_documentos (
    cliente_id INTEGER NOT NULL, ts REAL NOT NULL, mes TEXT NOT NULL, source TEXT, archivo TEXT, ext TEXT,
    paginas INTEGER, bytes INTEGER, hash TEXT, llamadas INTEGER NOT NULL DEFAULT 0, tok_in INTEGER NOT NULL DEFAULT 0,
    tok_out INTEGER NOT NULL DEFAULT 0, coste REAL NOT NULL DEFAULT 0, resultado TEXT NOT NULL, codigo TEXT, etapa TEXT)"""
INDICES = ("CREATE INDEX IF NOT EXISTS idx_ia_documentos_mes ON ia_documentos (mes, cliente_id)",
           "CREATE INDEX IF NOT EXISTS idx_ia_documentos_hash ON ia_documentos (cliente_id, hash)")
REMITENTES = """CREATE TABLE IF NOT EXISTS remitentes_no_factura (
    cliente_id INTEGER NOT NULL, remitente TEXT NOT NULL, veces INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (cliente_id, remitente))"""
FICHERO_REMITENTE = """CREATE TABLE IF NOT EXISTS fichero_remitente (
    cliente_id INTEGER NOT NULL, nombre TEXT NOT NULL, remitente TEXT NOT NULL,
    PRIMARY KEY (cliente_id, nombre))"""
# Descarte de algo que no era factura: cuenta para la memoria del remitente. Un duplicado o una factura vieja, no.
CODIGOS_REMITENTE = frozenset({
    "no_parece_factura", "sin_nif_titular", "nif_distinto", "mas_de_10_paginas", "plantilla",
    "imagen_correo", "demasiado_grande", "remitente_habitual",
})
UMBRAL_REMITENTE = 3
FACTURA = ("ingreso", "gasto")
_LISTO: set = set()
_doc: contextvars.ContextVar = contextvars.ContextVar("ia_documento", default=None)


def tabla(c) -> None:
    from core.db import PgConn
    marca = getattr(c, "_url", None) if isinstance(c, PgConn) else id(c)
    if marca in _LISTO: return
    c.execute(TABLA)
    for i in INDICES: c.execute(i)
    c.execute(REMITENTES)
    c.execute(FICHERO_REMITENTE)
    c.commit()
    if isinstance(c, PgConn): _LISTO.add(marca)


@contextmanager
def contar():
    """with contar() as acc: acc = {'llamadas', 'tok_in', 'tok_out'} de las llamadas a la IA hechas dentro (core.llm)."""
    acc = {"llamadas": 0, "tok_in": 0, "tok_out": 0}
    tok = _doc.set(acc)
    try: yield acc
    finally: _doc.reset(tok)


def anotar_llamada(tok_in: int, tok_out: int) -> None:
    """core.llm, tras cada llamada: suma al documento en curso (si lo hay)."""
    acc = _doc.get()
    if acc is None: return
    acc["llamadas"] += 1; acc["tok_in"] += int(tok_in or 0); acc["tok_out"] += int(tok_out or 0)


def resultado_de(r: str) -> str:
    """'factura' | 'revisar' | 'no_detectada' | 'otro' (no_factura, descartar, error...)."""
    if r in FACTURA: return "factura"
    if r == "revisar": return "revisar"
    if r in ("no es tuya", "descartada", "antigua", "duplicada", "repetida"): return "no_detectada"
    return "otro"


def fuente(nombre: str, origen: str | None = None) -> str:
    if origen: return origen
    n = str(nombre or "")
    for p, f in (("gmail_", "gmail"), ("tg_", "telegram"), ("imap_", "imap"), ("outlook_", "outlook")):
        if n.startswith(p): return f
    return "drive"


def registrar(con, cid, ruta, origen, r: str, codigo, acc: dict, paginas=None, h=None, ia: bool = False, etapa: str | None = None) -> None:
    from core import formatos, ia_limites
    try:
        tabla(con)
        nombre = getattr(ruta, "name", str(ruta))
        try: tam = ruta.stat().st_size
        except Exception: tam = None  # noqa: BLE001
        res = resultado_de(r)
        if res == "otro" and r == "no_factura": res, codigo = "no_detectada", codigo or "no_parece_factura"
        if etapa not in ("prefiltro", "criba", "ia"):
            etapa = "ia" if (ia or acc["llamadas"]) else "prefiltro"
        con.execute("INSERT INTO ia_documentos (cliente_id, ts, mes, source, archivo, ext, paginas, bytes, hash, llamadas, tok_in, "
                    "tok_out, coste, resultado, codigo, etapa) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (int(cid), time.time(), time.strftime("%Y-%m"), fuente(nombre, origen), nombre[:300], formatos.ext(ruta),
                     paginas, tam, h, acc["llamadas"], acc["tok_in"], acc["tok_out"], ia_limites.coste(acc["tok_in"], acc["tok_out"]),
                     res, (codigo or (r if res == "otro" else None)), etapa))
        con.commit()
    except Exception as e:  # noqa: BLE001
        try: con.rollback()
        except Exception: pass  # noqa: BLE001
        print("ia_documentos: no se pudo apuntar", type(e).__name__, str(e)[:120])


def ya_descartado(con, cid, h: str) -> str | None:
    """Código con el que ya se descartó este mismo archivo (hash) en esta cuenta, o None. Para no pagar la IA dos veces."""
    try:
        tabla(con)
        r = con.execute("SELECT codigo FROM ia_documentos WHERE cliente_id=? AND hash=? AND resultado='no_detectada' LIMIT 1",
                        (int(cid), h)).fetchone()
        return (r[0] or "no_detectada") if r else None
    except Exception:  # noqa: BLE001
        try: con.rollback()
        except Exception: pass  # noqa: BLE001
        return None


def resumen(con, mes: str, cliente_id: int | None = None) -> dict:
    """Coste del mes por resultado, motivo, extensión y fuente (y por cuenta), para el administrador."""
    tabla(con)
    filtro, args = "mes=?", [mes]
    if cliente_id is not None: filtro += " AND cliente_id=?"; args.append(int(cliente_id))

    def grupos(col: str) -> list[dict]:
        filas = con.execute(f"SELECT {col}, COUNT(*), SUM(llamadas), SUM(coste) FROM ia_documentos WHERE {filtro} "
                            f"GROUP BY {col} ORDER BY SUM(coste) DESC", tuple(args)).fetchall()
        return [{"clave": f[0] if f[0] is not None else "", "documentos": int(f[1]), "llamadas": int(f[2] or 0),
                 "coste": round(float(f[3] or 0), 4)} for f in filas]

    t = con.execute(f"SELECT COUNT(*), SUM(llamadas), SUM(coste), SUM(CASE WHEN etapa='prefiltro' THEN 1 ELSE 0 END) "
                    f"FROM ia_documentos WHERE {filtro}", tuple(args)).fetchone()
    motivos = con.execute(f"SELECT resultado, codigo, etapa, COUNT(*), SUM(llamadas), SUM(coste) FROM ia_documentos WHERE {filtro} "
                          f"GROUP BY resultado, codigo, etapa ORDER BY SUM(coste) DESC", tuple(args)).fetchall()
    return {"mes": mes, "cliente_id": cliente_id,
            "total": {"documentos": int(t[0] or 0), "llamadas": int(t[1] or 0), "coste": round(float(t[2] or 0), 4),
                      "sin_ia": int(t[3] or 0)},
            "por_resultado": grupos("resultado"),
            "por_motivo": [{"resultado": f[0], "codigo": f[1] or "", "etapa": f[2] or "", "documentos": int(f[3]),
                            "llamadas": int(f[4] or 0), "coste": round(float(f[5] or 0), 4)} for f in motivos],
            "por_extension": grupos("ext"), "por_fuente": grupos("source"),
            "por_cliente": grupos("cliente_id") if cliente_id is None else []}


def _direccion(remitente) -> str:
    from core.correo_filtro import direccion
    return direccion(remitente)


def _con_propia(con):
    """(conexión, ¿hay que cerrarla?). Si no nos pasan una, abre la de la cuenta en curso."""
    if con is not None:
        tabla(con)
        return con, False
    import os
    from core.db import connect
    import config
    ruta = os.getenv("FACTURAS_DB")
    if not ruta and os.getenv("FACTURAS_TESTING"):
        raise RuntimeError("FACTURAS_DB no definida en modo pruebas")
    c = connect(ruta or config.DB_PATH)
    tabla(c)
    return c, True


def apuntar_previo(con, cid, nombre: str, codigo: str, source: str) -> bool:
    """Fila a 0 € de un correo saltado antes de bajarlo. False si ya estaba (no se vuelve a contar)."""
    tabla(con)
    nombre = str(nombre or "")[:300]
    if con.execute("SELECT 1 FROM ia_documentos WHERE cliente_id=? AND archivo=? AND codigo=? AND etapa='prefiltro' LIMIT 1",
                   (int(cid), nombre, codigo)).fetchone():
        return False
    con.execute("INSERT INTO ia_documentos (cliente_id, ts, mes, source, archivo, ext, paginas, bytes, hash, llamadas, tok_in, "
                "tok_out, coste, resultado, codigo, etapa) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (int(cid), time.time(), time.strftime("%Y-%m"), source, nombre, "", None, None, None,
                 0, 0, 0, 0.0, "no_detectada", codigo, "prefiltro"))
    con.commit()
    return True


def recordar_fichero(cliente_id, nombre, remitente, con=None) -> None:
    r = _direccion(remitente)
    if not r or not nombre:
        return
    c, propia = _con_propia(con)
    try:
        nombre = str(nombre)[:200]
        if c.execute("SELECT 1 FROM fichero_remitente WHERE cliente_id=? AND nombre=?", (int(cliente_id), nombre)).fetchone():
            c.execute("UPDATE fichero_remitente SET remitente=? WHERE cliente_id=? AND nombre=?", (r, int(cliente_id), nombre))
        else:
            c.execute("INSERT INTO fichero_remitente (cliente_id, nombre, remitente) VALUES (?,?,?)", (int(cliente_id), nombre, r))
        c.commit()
    finally:
        if propia: c.close()


def remitente_de(cliente_id, nombre, con=None) -> str | None:
    if not nombre:
        return None
    try:
        c, propia = _con_propia(con)
    except Exception:  # noqa: BLE001
        return None
    try:
        f = c.execute("SELECT remitente FROM fichero_remitente WHERE cliente_id=? AND nombre=?",
                      (int(cliente_id), str(nombre)[:200])).fetchone()
        return f[0] if f else None
    finally:
        if propia: c.close()


def anotar_remitente(cliente_id, remitente, con=None) -> int:
    """Suma un no-factura de ese remitente. 0 si no hay correo."""
    r = _direccion(remitente)
    if not r:
        return 0
    c, propia = _con_propia(con)
    try:
        f = c.execute("SELECT veces FROM remitentes_no_factura WHERE cliente_id=? AND remitente=?", (int(cliente_id), r)).fetchone()
        n = int(f[0]) + 1 if f else 1
        if f:
            c.execute("UPDATE remitentes_no_factura SET veces=? WHERE cliente_id=? AND remitente=?", (n, int(cliente_id), r))
        else:
            c.execute("INSERT INTO remitentes_no_factura (cliente_id, remitente, veces) VALUES (?,?,?)", (int(cliente_id), r, n))
        c.commit()
        return n
    finally:
        if propia: c.close()


def omitir_remitente(cliente_id, remitente, con=None) -> bool:
    r = _direccion(remitente)
    if not r:
        return False
    c, propia = _con_propia(con)
    try:
        f = c.execute("SELECT veces FROM remitentes_no_factura WHERE cliente_id=? AND remitente=?", (int(cliente_id), r)).fetchone()
        return bool(f and int(f[0]) >= UMBRAL_REMITENTE)
    finally:
        if propia: c.close()


def olvidar_remitente(cliente_id, remitente, con=None) -> None:
    """Restaurar desaprende: ese remitente vuelve a mirarse."""
    r = _direccion(remitente) or str(remitente or "").strip().lower()
    if "@" not in r:
        return
    try:
        c, propia = _con_propia(con)
    except Exception:  # noqa: BLE001
        return
    try:
        c.execute("DELETE FROM remitentes_no_factura WHERE cliente_id=? AND remitente=?", (int(cliente_id), r))
        c.commit()
    finally:
        if propia: c.close()
