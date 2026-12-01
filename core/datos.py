"""Capa de datos (antes ui/data.py de la app Streamlit): acceso a la BD (siempre por cliente_id), plan, abonos, desglose de IVA
y los cálculos del 303 / 130. Sin pantallas: la usan la API (api/) y core/."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from dataclasses import dataclass

import copy
import functools
import threading
import time

import pandas as pd

from core import db as _cdb
from core.modelos import aplica_130, tipo_cliente

try:  # backend lives in core/ since the restructure; root auth.py shim kept as fallback
    from core import auth
except ImportError:  # pragma: no cover
    import auth

CONF_MIN = 0.85  # confianza below this (and revisada=0) needs review and is left out of 303/130
TOL = 0.02       # same tolerance as pipeline.py
RATES = (21, 10, 4, 0)
from core.pipeline import FACTURAS_MES
FREE_MONTHLY = FACTURAS_MES["free"]   # el límite real del plan Gratis (core.pipeline), no una copia
PLAN_NAMES = {"free": "Free", "pro": "Pro", "premium": "Premium", "business": "Premium"}
# !!! DEV ONLY !!! With LEDGERLY_DEV_BILLING=1 the Pro trial button really sets plan='pro' without payment (no Stripe yet).
# Never set this variable in production. The Plan screen shows a "Dev billing" banner while it is on.
DEV_BILLING = os.environ.get("LEDGERLY_DEV_BILLING") == "1" and not os.environ.get("K_SERVICE")  # nunca en Cloud Run
SYNC_COLS = ("last_sync", "ultima_sync", "ultimo_sync", "synced_at", "sincronizado", "ultima_sincronizacion")
SOURCES = ("gmail", "drive", "telegram")


def db_path() -> str:
    """Read on every call (not at import) so tests can point FACTURAS_DB at different copies in one process."""
    return os.environ.get("FACTURAS_DB", "facturas.db")


def db() -> sqlite3.Connection:
    """New connection; always use as `with closing(db()) as c:` so it is closed after each run."""
    c = _cdb.connect(db_path(), timeout=10)
    if isinstance(c, sqlite3.Connection): c.execute("PRAGMA busy_timeout=10000")  # en Postgres seria un SELECT 1 (ida y vuelta)
    return c


# ---------- per-client read cache ----------
# Reads keyed by cliente_id + DB version. SQLite: version = file mtime, so any write (also from the sync/bot
# process) refreshes it. Postgres: TTL 30 s (2 s in the API, which may run on several instances: CACHE_TTL_S) plus
# invalidate() after every write from this instance.
# Off under tests (FACTURAS_TESTING), where mocks change between runs without touching the DB.
_CACHE_ON = os.environ.get("FACTURAS_TESTING") != "1" or os.environ.get("FACTURAS_CACHE_IN_TESTS") == "1"
_CACHED = []


def _cached(fn):
    """Memo con caducidad (CACHE_TTL_S, 2 s en la API) por argumentos; devuelve copias para que nadie cambie lo guardado."""
    if not _CACHE_ON: return fn
    guardado: dict = {}
    cerrojo = threading.Lock()

    @functools.wraps(fn)
    def f(*a, **k):
        ttl = float(os.environ.get("CACHE_TTL_S") or 30)
        clave = (a, tuple(sorted(k.items())))
        with cerrojo: hit = guardado.get(clave)
        if hit and time.monotonic() - hit[0] < ttl: return copy.deepcopy(hit[1])
        v = fn(*a, **k)
        with cerrojo:
            if len(guardado) > 1024: guardado.clear()   # tope de memoria: muchas cuentas a la vez
            guardado[clave] = (time.monotonic(), v)
        return copy.deepcopy(v)
    f.clear = guardado.clear
    _CACHED.append(f); return f


def _ver(path: str) -> int:
    if _cdb.is_pg(): return 0
    v = 0
    for p_ in (path, path + "-wal"):
        try: v += os.stat(p_).st_mtime_ns
        except OSError: pass
    return v


def invalidate() -> None:
    """Drop cached per-client reads (call after approve / edit / plan change / ingest / sync)."""
    for f in _CACHED: f.clear()


@functools.lru_cache(maxsize=None)   # una vez por BD y proceso
def _init_db(path: str) -> bool:
    auth.init_db(db=path)  # idempotent schema setup, once per DB path per server process
    try:  # also the core schema (e.g. clientes.tipo), which auth.init_db does not migrate
        from core.db import connect, init_db as _core_init
        _core_init(connect(path)).close()
    except ImportError:
        pass
    return True


def init_db() -> None:
    """Run auth.init_db() once for the current DB path (cached per server process)."""
    _init_db(db_path())


# ---------- plan ----------
def current_plan(user: dict | None) -> str:
    """'free' | 'pro' | 'premium'. DB value via get_plan, falling back to the login dict."""
    u = user or {}
    p_ = None
    if u.get("id") is not None:
        try: p_ = _get_plan(int(u["id"]), db_path(), _ver(db_path()))
        except (*_cdb.Error, ValueError): p_ = None
    p_ = str(p_ or u.get("plan") or "free").strip().lower()
    p_ = "premium" if p_ == "business" else p_
    return p_ if p_ in PLAN_NAMES else "free"


@_cached
def _get_plan(uid: int, path: str, ver: int):
    return auth.get_plan(uid, db=path)


def set_plan_safe(uid: int, plan: str) -> None:
    """set_plan that works whether auth accepts 'premium' or the older 'business'."""
    try:
        auth.set_plan(uid, plan, db=db_path())
    except ValueError:
        if plan != "premium": raise
        auth.set_plan(uid, "business", db=db_path())
    finally:
        invalidate()


# ---------- invoices ----------
def load_client(cid: int) -> tuple[tuple, pd.DataFrame]:
    """(nombre, nif) of the client and all its facturas, with normalised flags (cuadra, revisada, irpf, lowconf)."""
    return _load_client(int(cid), db_path(), _ver(db_path()))


@_cached
def _load_client(cid: int, path: str, ver: int) -> tuple[tuple, pd.DataFrame]:
    with closing(db()) as c:
        cli = c.execute("SELECT nombre, nif FROM clientes WHERE id=?", (cid,)).fetchone() or ("?", "")
        t = pd.read_sql("SELECT rowid AS rid, * FROM facturas WHERE cliente_id=?", c, params=(cid,))
    return cli, normalizar_facturas(t)


def normalizar_facturas(t: pd.DataFrame) -> pd.DataFrame:
    """Columnas derivadas de las filas de facturas (también las de una página o una fila suelta: core.consultas)."""
    t["cuadra"] = t.cuadra.fillna(0).astype(int).astype(bool)
    t["revisada"] = t.revisada.fillna(0).astype(int).astype(bool)
    t["irpf"] = pd.to_numeric(t["irpf"], errors="coerce").fillna(0.0) if "irpf" in t else 0.0  # amount withheld; NULL = 0
    conf = pd.to_numeric(t["confianza"], errors="coerce") if "confianza" in t else pd.Series(float("nan"), index=t.index)
    conf = conf.where(~(conf > 1), conf / 100)  # accept 0-1 or 0-100
    t["lowconf"] = (conf < CONF_MIN).fillna(False) & ~t.revisada  # NULL confianza never counts as low
    return t


def pending(df: pd.DataFrame) -> pd.DataFrame:
    """Rows that need review: unsorted, amounts don't add up, or low confidence (and not yet reviewed). Discarded rows and
    documents filed in 'No son facturas' never need review."""
    return df[((df.tipo == "revisar") | (~df.cuadra) | df.lowconf) & (~df.revisada) & ~df.tipo.isin(["descartar", "no_factura"])]


def no_invoices(df: pd.DataFrame) -> pd.DataFrame:
    """Documents filed in 'No son facturas' (quotes, delivery notes, newsletters...): they never count."""
    return df[df.tipo == "no_factura"]


def approved(df: pd.DataFrame) -> pd.DataFrame:
    """Income/expense rows that count for 303/130: add up (or reviewed) and not low-confidence."""
    return df[df.tipo.isin(["ingreso", "gasto"]) & (df.cuadra | df.revisada) & ~df.lowconf]


def review_count(t: pd.DataFrame, cid: int, anio: int, trim: int) -> int:
    """Single source for the review counter (sidebar label and 'Por revisar' card): pending rows of this client in the quarter."""
    q = t[(t.anio == anio) & (t.trimestre == trim)]
    if "cliente_id" in q: q = q[q.cliente_id == cid]
    return len(pending(q))


def month_totals(t: pd.DataFrame, today) -> dict[str, float]:
    """Ingresos, gastos (base, sin IVA) and resultado = ingresos - gastos for the month of `today`."""
    fd = pd.to_datetime(t.fecha, errors="coerce")
    m = t[(fd.dt.year == today.year) & (fd.dt.month == today.month)]
    b = pd.to_numeric(m.base, errors="coerce").fillna(0.0)
    ing = float(b[m.tipo == "ingreso"].sum()); gas = float(b[m.tipo == "gasto"].sum())
    return {"ingresos": ing, "gastos": gas, "resultado": ing - gas}


def quarter_totals(ok: pd.DataFrame) -> dict[str, float]:
    """Same as month_totals but over approved rows (Ctx.ok) of the selected quarter: base without VAT."""
    b = pd.to_numeric(ok.base, errors="coerce").fillna(0.0)
    ing = float(b[ok.tipo == "ingreso"].sum()); gas = float(b[ok.tipo == "gasto"].sum())
    return {"ingresos": ing, "gastos": gas, "resultado": ing - gas}


def plazo(y: int, q: int):
    """Last day to file the 303/130 of quarter q of year y: 20 Apr/Jul/Oct, 30 Jan; a weekend moves it to Monday."""
    from datetime import date, timedelta
    d = date(y + 1, 1, 30) if q == 4 else date(y, 3 * q + 1, 20)
    while d.weekday() >= 5: d += timedelta(days=1)
    return d


def filing_deadline(today) -> tuple[int, int, "date"]:
    """(year, quarter, last day) of the next 303/130 filing window (see plazo)."""
    last_day = plazo
    y, q = today.year, (today.month - 1) // 3   # last finished quarter (0 = Q4 of last year)
    if q == 0: y, q = y - 1, 4
    if last_day(y, q) < today: y, q = (y, q + 1) if q < 4 else (y + 1, 1)
    return y, q, last_day(y, q)


@dataclass
class Ctx:
    """Everything a logged-in screen needs for the selected client and quarter."""
    cid: int
    cli: tuple
    t: pd.DataFrame
    plan: str
    anio: int
    trim: int

    @property
    def q(self) -> pd.DataFrame:
        """All rows of the selected year and quarter."""
        return self.t[(self.t.anio == self.anio) & (self.t.trimestre == self.trim)]

    @property
    def pend(self) -> pd.DataFrame:
        """Rows of the quarter that need review."""
        return pending(self.q)

    @property
    def ok(self) -> pd.DataFrame:
        """Approved income/expense rows of the quarter (the ones that count for 303/130)."""
        return approved(self.q)


DEMO_MSG = "Demo de solo lectura: no se pueden subir ni editar facturas."


def is_demo(cid) -> bool:
    """Read-only demo account? (core.pipeline.es_demo, Backend Dev 66b7824). Any error -> False."""
    try:
        return _is_demo(int(cid), db_path(), _ver(db_path()))
    except Exception:  # noqa: BLE001
        return False


@_cached
def _is_demo(cid: int, path: str, ver: int) -> bool:
    try:
        with closing(db()) as c:
            return bool(_demo(c, cid))
    except Exception:  # noqa: BLE001
        return False


def _demo(c, cid) -> bool:
    from core.pipeline import es_demo
    return es_demo(c, cid)


AUDIT_COLS = ("tipo", "emisor_nombre", "emisor_nif", "numero", "fecha", "base", "iva", "irpf", "total", "cuadra", "revisada")


def _audit(c, cid: int, rid: int, accion: str, antes: dict | None, despues: dict | None) -> None:
    """Change log (facturas_cambios): what the AI had read and what the user changed it to. Never blocks the edit."""
    import json, time
    try:
        c.execute("CREATE TABLE IF NOT EXISTS facturas_cambios (cliente_id INTEGER NOT NULL, factura_rowid INTEGER NOT NULL, ts REAL NOT NULL, "
                  "accion TEXT NOT NULL, antes TEXT, despues TEXT)")
        c.execute("INSERT INTO facturas_cambios (cliente_id, factura_rowid, ts, accion, antes, despues) VALUES (?,?,?,?,?,?)",
                  (int(cid), int(rid), time.time(), accion, json.dumps(antes, default=str, ensure_ascii=False) if antes else None,
                   json.dumps(despues, default=str, ensure_ascii=False) if despues else None))
    except Exception:  # noqa: BLE001
        pass


def _fila(c, cid: int, rid: int) -> dict | None:
    r = c.execute(f"SELECT {', '.join(AUDIT_COLS)} FROM facturas WHERE rowid=? AND cliente_id=?", (rid, cid)).fetchone()
    return dict(zip(AUDIT_COLS, r)) if r else None


def approve(cid: int, rid: int) -> None:
    """Mark one row reviewed. WHERE cliente_id stops writes to other clients' rows (IDOR)."""
    with closing(db()) as c, c:
        if _demo(c, cid): return
        antes = _fila(c, cid, rid)
        c.execute("UPDATE facturas SET revisada=1 WHERE rowid=? AND cliente_id=?", (rid, cid))
        if antes: _audit(c, cid, rid, "aprobada", None, None)
    invalidate()


def es_factura(cid: int, rid: int) -> None:
    """'Sí es una factura': a document filed in 'No son facturas' goes back to the review inbox, as income or expense by
    the NIFs read (or unsorted) and never approved on its own, since the engine took it for something else."""
    from core.motor import limpia
    with closing(db()) as c, c:
        if _demo(c, cid): return
        r = c.execute("SELECT emisor_nif, receptor_nif, confianza FROM facturas WHERE rowid=? AND cliente_id=? AND tipo='no_factura'",
                      (rid, cid)).fetchone()
        if not r: return
        mi = limpia((c.execute("SELECT nif FROM clientes WHERE id=?", (cid,)).fetchone() or ("",))[0])
        tipo = "ingreso" if mi and limpia(r[0]) == mi else "gasto" if mi and limpia(r[1]) == mi else "revisar"
        conf = min(float(r[2] or 0) / (100 if float(r[2] or 0) > 1 else 1), 0.5)
        antes = _fila(c, cid, rid)
        c.execute("UPDATE facturas SET tipo=?, confianza=?, revisada=0, motivo=? WHERE rowid=? AND cliente_id=?",
                  (tipo, conf, "marcada como factura por ti: comprueba los datos y apruébala", rid, cid))
        _audit(c, cid, rid, "es factura", {"tipo": antes["tipo"]} if antes else None, {"tipo": tipo})
    invalidate()


def no_es_factura(cid: int, rid: int) -> None:
    """'No es una factura' from the review inbox: the row goes to 'No son facturas' (it never counts)."""
    with closing(db()) as c, c:
        if _demo(c, cid): return
        antes = _fila(c, cid, rid)
        if not antes or antes["tipo"] == "no_factura": return
        c.execute("UPDATE facturas SET tipo='no_factura', motivo=? WHERE rowid=? AND cliente_id=?", ("no es una factura (lo dijiste tú)", rid, cid))
        _audit(c, cid, rid, "no es factura", {"tipo": antes["tipo"]}, {"tipo": "no_factura"})
    invalidate()


def ticket_negocio(cid: int, rid: int, si: bool, recordar: bool = False) -> None:
    """One-tap answer for a ticket without the client's NIF. Yes: business expense with its VAT in the cost (it can't be
    deducted without an invoice in the client's name). No: discarded. With recordar, the supplier's next tickets get the
    same answer on their own (reglas_proveedor). A yes on a ticket whose amounts didn't add up stays in the inbox until
    the total is checked."""
    import time
    from core.motor import TICKET_NEGOCIO, TICKET_PERSONAL, limpia, nif_factura_valido, nota_iva_ticket, ticket_a_gasto
    with closing(db()) as c, c:
        if _demo(c, cid): return
        r = c.execute("SELECT base, iva, irpf, total, cuadra, emisor_nif, emisor_nombre FROM facturas WHERE rowid=? AND cliente_id=?",
                      (rid, cid)).fetchone()
        if not r: return
        antes = _fila(c, cid, rid)
        if si:
            d = dict(zip(("base", "iva", "irpf", "total"), r[:4]))
            nota = nota_iva_ticket(ticket_a_gasto(d))
            cuadra = bool(r[4])
            c.execute("""UPDATE facturas SET tipo='gasto', base=?, iva=?, iva_desglose=NULL, revisada=?, motivo=?
                         WHERE rowid=? AND cliente_id=?""",
                      (d["base"], d["iva"], int(cuadra), TICKET_NEGOCIO + nota + ("" if cuadra else "; comprueba el total: la base + IVA leídos no cuadraban"),
                       rid, cid))
        else:
            c.execute("UPDATE facturas SET tipo='descartar', revisada=1, motivo=? WHERE rowid=? AND cliente_id=?", (TICKET_PERSONAL, rid, cid))
        despues = _fila(c, cid, rid)
        _audit(c, cid, rid, "ticket del negocio" if si else "ticket personal", antes, despues)
        en = limpia(r[5])
        if recordar and nif_factura_valido(en):
            c.execute("DELETE FROM reglas_proveedor WHERE cliente_id=? AND emisor_nif=?", (cid, en))
            c.execute("INSERT INTO reglas_proveedor (cliente_id, emisor_nif, emisor_nombre, decision, ts) VALUES (?,?,?,?,?)",
                      (cid, en, (r[6] or "").strip()[:120], "negocio" if si else "personal", time.time()))
    invalidate()


def supplier_rules(cid: int) -> list[dict]:
    """Remembered answers for NIF-less tickets: [{emisor_nif, emisor_nombre, decision}] (newest first)."""
    try:
        with closing(db()) as c:
            rows = c.execute("SELECT emisor_nif, emisor_nombre, decision FROM reglas_proveedor WHERE cliente_id=? ORDER BY ts DESC",
                             (int(cid),)).fetchall()
    except _cdb.Error:
        return []
    return [dict(zip(("emisor_nif", "emisor_nombre", "decision"), r)) for r in rows]


def forget_rule(cid: int, nif: str) -> None:
    """Delete one remembered ticket answer: that supplier's next tickets are asked about again."""
    with closing(db()) as c, c:
        if _demo(c, cid): return
        c.execute("DELETE FROM reglas_proveedor WHERE cliente_id=? AND emisor_nif=?", (int(cid), str(nif)))
    invalidate()


EXPORT_MAX_BYTES = 150 * 1024 * 1024   # originals included up to this size (the ZIP is built in memory)


def export_todo(cid: int, user: dict) -> tuple[bytes, dict]:
    """ZIP with cuenta.json, facturas.csv (all quarters, formula-safe), cambios.csv and archivos/ (originals).
    Returns (zip bytes, {"archivos": n, "omitidos": n})."""
    import io, json, zipfile
    from core import storage
    with closing(db()) as c:
        t = pd.read_sql("SELECT * FROM facturas WHERE cliente_id=?", c, params=(int(cid),))
        try:
            cambios = pd.read_sql("SELECT factura_rowid, ts, accion, antes, despues FROM facturas_cambios WHERE cliente_id=?", c, params=(int(cid),))
        except Exception:  # noqa: BLE001  (no edits yet: the table doesn't exist)
            cambios = pd.DataFrame(columns=["factura_rowid", "ts", "accion", "antes", "despues"])
    cuenta = {"correo": user.get("email"), "plan": user.get("plan"), "alta": user.get("created_at"), **client_settings(cid),
              "exportado": pd.Timestamp.now(tz="UTC").isoformat()}
    buf, n, omit, total = io.BytesIO(), 0, 0, 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("cuenta.json", json.dumps(cuenta, ensure_ascii=False, indent=2, default=str))
        z.writestr("facturas.csv", csv_safe(t))
        z.writestr("cambios.csv", csv_safe(cambios))
        z.writestr("LEEME.txt", "Exportación de Cuadrano: cuenta.json (tu cuenta), facturas.csv (todas tus facturas y lo que leyó la IA), "
                                "cambios.csv (lo que corregiste tú) y archivos/ (los documentos originales).\n")
        for k in storage.listar_todo(f"sync/{int(cid)}") + storage.listar_todo(f"archivo/{int(cid)}"):
            if "/.descartados/" in k: continue
            try:
                data = storage.leer(k)
            except Exception:  # noqa: BLE001
                omit += 1; continue
            if total + len(data) > EXPORT_MAX_BYTES: omit += 1; continue
            z.writestr("archivos/" + k, data); total += len(data); n += 1
    return buf.getvalue(), {"archivos": n, "omitidos": omit}


def client_settings(cid: int) -> dict:
    """{nombre, nif, tipo, negocio} of the workspace (Ajustes)."""
    r = _client_row(int(cid), db_path(), _ver(db_path())) or {}
    return {k: (r.get(k) or ("autonomo" if k == "tipo" else "")) for k in ("nombre", "nif", "tipo", "negocio")}


def update_client(cid: int, *, nombre: str, nif: str, tipo: str, negocio: str) -> str | None:
    """Save Ajustes. Returns an error message (Spanish) or None. The NIF must be valid and not used by another workspace;
    it decides income vs expense for new documents, so a typo would misclassify everything."""
    from core.motor import nif_valido
    nombre, negocio = (nombre or "").strip()[:120], (negocio or "").strip()[:200]
    nif = (nif or "").upper().replace("-", "").replace(" ", "").strip()
    if not nombre: return "El nombre no puede estar vacío."
    if not nif_valido(nif): return "Ese NIF/CIF no es válido (revisa la letra o el dígito de control)."
    if tipo not in ("autonomo", "sociedad"): return "Tipo no válido."
    with closing(db()) as c, c:
        if _demo(c, cid): return DEMO_MSG
        if c.execute("SELECT 1 FROM clientes WHERE nif=? AND id<>?", (nif, int(cid))).fetchone():
            return "Ese NIF/CIF ya tiene su propio espacio en Cuadrano. Escríbenos si es tuyo."
        from core import uso
        vieja = uso.clave(c, cid)
        c.execute("UPDATE clientes SET nombre=?, nif=?, tipo=?, negocio=? WHERE id=?", (nombre, nif, tipo, negocio, int(cid)))
        uso.traspasar(c, cid, vieja)   # lo gastado este mes sigue contando con el NIF nuevo
    invalidate()
    return None


def update_invoice(cid: int, rid: int, *, tipo: str, nombre: str, nif: str, numero: str, fecha, base: float,
                   iva: float, irpf: float, total: float, cuadra: bool) -> None:
    """Save the Edit form and mark the row reviewed. anio/trimestre follow the date."""
    anio = trim_ = None
    if fecha is not None: anio, trim_ = fecha.year, (fecha.month - 1) // 3 + 1
    with closing(db()) as c, c:
        if _demo(c, cid): return
        antes = _fila(c, cid, rid)
        c.execute("""UPDATE facturas SET tipo=?, emisor_nombre=?, emisor_nif=?, numero=?, fecha=?, anio=?, trimestre=?,
            base=?, iva=?, irpf=?, total=?, cuadra=?, revisada=1 WHERE rowid=? AND cliente_id=?""",
            (tipo, nombre.strip(), nif.strip().upper().replace("-", "").replace(" ", ""), numero.strip(),
             fecha.isoformat() if fecha else None, anio, trim_, round(base, 2), round(iva, 2), round(irpf, 2),
             round(total, 2), int(cuadra), rid, cid))
        despues = _fila(c, cid, rid)
        if antes and despues and antes != despues:
            _audit(c, cid, rid, "editada", {k: v for k, v in antes.items() if despues.get(k) != v},
                   {k: v for k, v in despues.items() if antes.get(k) != v})
    invalidate()


def amounts_ok(base: float, iva: float, irpf: float, total: float) -> bool:
    """base + VAT − IRPF = total (within TOL). Works for negative credit notes too."""
    return abs(base + iva - irpf - total) < TOL


def ago(ts) -> str | None:
    """Human 'x min ago' for a timestamp, or None if it can't be parsed."""
    d = pd.to_datetime(ts, errors="coerce", utc=True)
    if pd.isna(d): return None
    s_ = max(0, (pd.Timestamp.now(tz="UTC") - d).total_seconds())
    if s_ < 60: return "hace un momento"
    if s_ < 3600: return f"hace {int(s_ // 60)} min"
    if s_ < 86400: return f"hace {int(s_ // 3600)} h"
    return f"hace {int(s_ // 86400)} d"


def last_sync(cid: int) -> dict[str, str]:
    """Per-client sync time if Backend Dev has added a column to clientes: generic or per source (e.g. last_sync_gmail)."""
    out: dict[str, str] = {}
    vals = _client_row(int(cid), db_path(), _ver(db_path()))
    if vals is None: return out
    cols = set(vals)  # no column names interpolated into SQL
    for o in SOURCES:
        for c_ in [f"{base}_{o}" for base in SYNC_COLS]:   # per source only: a generic time would show unlinked sources as synced
            a_ = ago(vals[c_]) if c_ in cols and vals.get(c_) else None
            if a_: out[o] = a_; break
    return out


@_cached
def _client_row(cid: int, path: str, ver: int) -> dict | None:
    """clientes row as {column: value} in one query (column names from the cursor), None on DB error."""
    try:
        with closing(db()) as c:
            cur = c.execute("SELECT * FROM clientes WHERE id=?", (cid,))
            row = cur.fetchone(); names = [d[0] for d in cur.description]
    except _cdb.Error:
        return None
    return dict(zip(names, row or (None,) * len(names)))


# ---------- credit notes ----------
_MISSING = object()


def field(r, k):
    """Value of column k for a pandas Series or an itertuples row; NaN/missing -> None."""
    v = r.get(k) if isinstance(r, pd.Series) else getattr(r, k, None)
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else v


def is_credit(r) -> bool:
    """Factura rectificativa. Source of truth: facturas.rectificativa (0/1) when the column exists (NULL = 0).
    Old DBs without the column: fall back to negative total/base."""
    has_col = ("rectificativa" in r.index) if isinstance(r, pd.Series) else (getattr(r, "rectificativa", _MISSING) is not _MISSING)
    if has_col:
        try: return int(field(r, "rectificativa") or 0) == 1
        except (TypeError, ValueError): return False
    try: return float(field(r, "total") or 0) < 0 or float(field(r, "base") or 0) < 0
    except (TypeError, ValueError): return False


# ---------- VAT by rate ----------
def _num(x) -> float | None:
    try: x = float(x)
    except (TypeError, ValueError): return None
    return None if pd.isna(x) else x


def parsed_desglose(r) -> list[tuple[float, float, float]] | None:
    """[(rate, base, cuota)] from iva_desglose JSON, or None if missing/invalid."""
    raw = field(r, "iva_desglose")
    if raw is None or not str(raw).strip(): return None
    try: items = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError): return None
    if not isinstance(items, list): return None
    out = []
    for it in items:
        if not isinstance(it, dict): return None
        rt, b, q_ = _num(it.get("tipo")), _num(it.get("base")), _num(it.get("cuota"))
        if rt is None or b is None or q_ is None: return None
        out.append((rt, b, q_))
    return out or None


def guess_rate(base: float, iva: float) -> int:
    """Nearest standard rate to VAT/base; abs() so credit notes (both negative) land in the right bucket."""
    if not base: return 0
    return min(RATES, key=lambda x: abs(x - 100 * abs(iva) / abs(base)))


def vat_lines(r) -> list[tuple[float, float, float]]:
    """Per-rate lines for one invoice. Uses iva_desglose only when its cuotas add up to the iva column,
    so the per-rate 303 always equals the single-figure 303."""
    base, iva = _num(r.base) or 0.0, _num(r.iva) or 0.0
    d = parsed_desglose(r)
    if d and abs(sum(x[2] for x in d) - iva) < TOL: return d
    return [(guess_rate(base, iva), base, iva)]


def vat_by_rate(ok: pd.DataFrame) -> dict[float, list[float]]:
    """{rate: [income base, VAT charged, expense base, VAT paid]} for approved rows; every standard rate present."""
    by: dict[float, list[float]] = {}
    for r in ok.itertuples():
        for rt, b, q_ in vat_lines(r):
            e = by.setdefault(rt, [0.0, 0.0, 0.0, 0.0])
            if r.tipo == "ingreso": e[0] += b; e[1] += q_
            else: e[2] += b; e[3] += q_
    for rt in RATES: by.setdefault(rt, [0.0, 0.0, 0.0, 0.0])
    return by


# ---------- Modelo 303 / 130 ----------
def modelo_303(ok: pd.DataFrame) -> float:
    """VAT charged on income minus VAT paid on expenses (credit notes are negative, so they subtract)."""
    return ok[ok.tipo == "ingreso"].iva.sum() - ok[ok.tipo == "gasto"].iva.sum()


def modelo_130(t: pd.DataFrame, anio: int, trim: int, cliente_id: int | None = None) -> dict[str, float] | None:
    """Quarter `trim` payment: max(0, 20% x YTD profit − YTD IRPF withheld − earlier payments of the year),
    where each earlier quarter is computed the same way (and floored at 0)."""
    if cliente_id is not None and not aplica_130(cliente_id):
        return None  # sociedades: no presentan 130
    y = approved(t[t.anio == anio])
    pagado, pago, ben, ret = 0.0, 0.0, 0.0, 0.0
    for tr in range(1, trim + 1):
        ytd = y[y.trimestre <= tr]
        ben = ytd[ytd.tipo == "ingreso"].base.sum() - ytd[ytd.tipo == "gasto"].base.sum()
        ret = ytd[ytd.tipo == "ingreso"].irpf.sum()  # IRPF withheld on income, year to date
        pago = max(0.0, 0.2 * ben - ret - pagado)
        if tr < trim: pagado += pago
    return {"profit": ben, "withheld": ret, "paid": pagado, "to_pay": pago}


def csv_safe(df: pd.DataFrame) -> bytes:
    """CSV for spreadsheets: text cells starting with = + - @ (or tab/CR) get a leading ' so they aren't run as formulas."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_numeric_dtype(out[col]) or pd.api.types.is_bool_dtype(out[col]): continue  # numbers stay numbers
        out[col] = out[col].map(lambda v: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v)
    return out.to_csv(index=False).encode("utf-8-sig")


# ---------- client type (autónomo / sociedad) ----------
def aplica_130(cid: int) -> bool:
    """Modelo 130 only for autónomos. Prefer core.modelos.aplica_130; else clientes.tipo; default autónomo."""
    return _aplica_130(int(cid), db_path(), _ver(db_path()))


@_cached
def _aplica_130(cid: int, path: str, ver: int) -> bool:
    for mod in ("core.modelos", "modelos"):
        try:
            m = __import__(mod, fromlist=["aplica_130"])
            return bool(m.aplica_130(int(cid), db_path()))
        except (ImportError, AttributeError):
            continue
        except Exception:
            break
    try:
        with closing(db()) as c:
            if "tipo" in [r[1] for r in c.execute("PRAGMA table_info(clientes)")]:
                r = c.execute("SELECT tipo FROM clientes WHERE id=?", (int(cid),)).fetchone()
                return not (r and (r[0] or "").strip().lower() == "sociedad")
    except Exception:
        pass
    return True


# ---------- nombres para la API (antes en ui/components.py) ----------
CAT = {"ingreso": "Ingreso", "gasto": "Gasto", "revisar": "Sin clasificar", "descartar": "Descartada", "duplicada": "Duplicada",
       "no_factura": "No es factura"}


def vendor(r) -> str:
    """Nombre del emisor; si falta, el nombre del archivo."""
    n = field(r, "emisor_nombre")
    if n is None or not str(n).strip():
        n = field(r, "archivo") or "Proveedor desconocido"
    return n


def contraparte(r) -> str:
    """Con quién es la factura: el cliente en los ingresos (el emisor eres tú), el proveedor en los gastos."""
    if field(r, "tipo") != "ingreso": return vendor(r)
    n, nif = field(r, "receptor_nombre"), field(r, "receptor_nif")
    if n is not None and str(n).strip(): return str(n)
    if nif is not None and str(nif).strip() and str(nif) != "Sin NIF": return f"Cliente {nif}"
    return "Cliente sin identificar"
