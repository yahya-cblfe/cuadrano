"""Enlace de solo lectura para el gestor: 30 días, revocable, con registro de accesos.

El gestor no tiene cuenta. El enlace enseña los modelos del trimestre, el libro de emitidas y el de
recibidas (CSV) y un ZIP con esos libros y los PDF. Un enlace por cuenta: al crear otro, el anterior deja de valer.
"""
import csv
import io
import secrets
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

DIAS = 30
QUE = {"ver": "Abrió el enlace", "csv": "Descargó un libro", "zip": "Descargó el ZIP"}
_PELIGRO = ("=", "+", "-", "@", "\t", "\r")


def _iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _url(token: str) -> str:
    import config
    return f"{config.api_app_url()}/gestor?t={token}"


def crear(con, cid: int) -> dict:
    """Nuevo enlace (30 días). Si ya había uno, deja de valer."""
    token = secrets.token_urlsafe(24)
    ahora = datetime.now(timezone.utc)
    con.execute("""INSERT INTO gestor_enlaces (cliente_id, token, creado, caduca, revocado) VALUES (?,?,?,?,NULL)
                   ON CONFLICT (cliente_id) DO UPDATE SET token=excluded.token, creado=excluded.creado,
                   caduca=excluded.caduca, revocado=NULL""",
                (int(cid), token, _iso(ahora), _iso(ahora + timedelta(days=DIAS))))
    con.commit()
    return estado(con, cid)


def revocar(con, cid: int) -> None:
    con.execute("UPDATE gestor_enlaces SET revocado=? WHERE cliente_id=? AND revocado IS NULL", (_iso(), int(cid)))
    con.commit()


def estado(con, cid: int) -> dict:
    """Lo que ve el dueño en Ajustes. El enlace solo sale si sigue vivo."""
    r = con.execute("SELECT token, creado, caduca, revocado FROM gestor_enlaces WHERE cliente_id=?", (int(cid),)).fetchone()
    log = [{"at": a, "what": QUE.get(q, q), "ip": ip or ""} for a, q, ip in con.execute(
        "SELECT ts, que, ip FROM gestor_visitas WHERE cliente_id=? ORDER BY id DESC LIMIT 20", (int(cid),)).fetchall()]
    if not r:
        return {"active": False, "url": None, "expires": None, "created": None, "revoked": False, "expired": False, "log": log}
    token, creado, caduca, revocado = r
    viva = not revocado and caduca > _iso()
    return {"active": viva, "url": _url(token) if viva else None, "expires": caduca, "created": creado,
            "revoked": bool(revocado), "expired": not revocado and caduca <= _iso(), "log": log}


def abrir(con, token: str, que: str, ip: str | None) -> int | None:
    """cliente_id si el enlace sigue vivo; anota la visita. None si no existe, está revocado o caducó."""
    if not token or len(token) > 80 or que not in QUE: return None
    r = con.execute("SELECT cliente_id, caduca, revocado FROM gestor_enlaces WHERE token=?", (token,)).fetchone()
    if not r or r[2] or r[1] <= _iso(): return None
    con.execute("INSERT INTO gestor_visitas (cliente_id, ts, que, ip) VALUES (?,?,?,?)",
                (int(r[0]), _iso(), que, (ip or "")[:64]))
    con.commit()
    return int(r[0])


def _trimestre(cid: int, y: int, q: int):
    from core.datos import approved, load_client, pending
    cli, t = load_client(int(cid))
    tq = t[(t.anio == y) & (t.trimestre == q)] if len(t) else t
    return cli, approved(tq), pending(tq)


def vista(cid: int, y: int, q: int) -> dict:
    """Modelos del trimestre y cuántas facturas entran en cada libro. Solo lo ya contado (aprobado)."""
    from api.facturas import _modelos
    from core.datos import plazo
    cli, ok, pend = _trimestre(cid, y, q)
    models = _modelos(int(cid), y, q)
    n = lambda tipo: int((ok.tipo == tipo).sum()) if len(ok) else 0
    return {"business": cli[0] or "", "nif": cli[1] or "",
            "quarter": (models[0]["quarter"] if models else {"year": y, "q": q, "deadline": plazo(y, q).isoformat()}),
            "models": [{"model": m["model"], "result": m["result"], "filed": m["filed"], "boxes": m["boxes"]} for m in models],
            "books": {"emitidas": n("ingreso"), "recibidas": n("gasto")}, "toReview": int(len(pend))}


def _celda(v) -> str:
    if v is None: return ""
    try:
        if v != v: return ""   # NaN
    except TypeError:
        pass
    s = str(v)
    return "'" + s if s[:1] in _PELIGRO else s


def _importe(v) -> str:
    try: return f"{float(v or 0):.2f}"
    except (TypeError, ValueError): return "0.00"


def csv_libro(ok, kind: str) -> bytes:
    """Libro de emitidas (ingresos) o recibidas (gastos) del trimestre, solo facturas que cuentan."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Fecha", "Numero", "NIF", "Nombre", "Base", "IVA", "IRPF", "Total"])
    tipo = "ingreso" if kind == "emitidas" else "gasto"
    filas = ok[ok.tipo == tipo] if len(ok) else ok
    for r in filas.itertuples():
        if tipo == "ingreso":
            nif, nombre = getattr(r, "receptor_nif", ""), getattr(r, "receptor_nombre", "") or ""
        else:
            nif, nombre = getattr(r, "emisor_nif", ""), getattr(r, "emisor_nombre", "") or ""
        w.writerow([_celda(getattr(r, "fecha", "")), _celda(getattr(r, "numero", "")), _celda(nif), _celda(nombre),
                    _importe(getattr(r, "base", 0)), _importe(getattr(r, "iva", 0)), _importe(getattr(r, "irpf", 0)),
                    _importe(getattr(r, "total", 0))])
    return buf.getvalue().encode("utf-8-sig")


def zip_trimestre(cid: int, y: int, q: int) -> bytes:
    """ZIP para enviar al gestor: los dos libros y los PDF de las facturas que cuentan."""
    from core import storage
    _, ok, _ = _trimestre(cid, y, q)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("libro_emitidas.csv", csv_libro(ok, "emitidas"))
        z.writestr("libro_recibidas.csv", csv_libro(ok, "recibidas"))
        vistos = set()
        for r in ok.itertuples():
            arch = Path(str(getattr(r, "archivo", "") or "")).name
            if not arch or arch in vistos: continue
            for k in (f"sync/{int(cid)}/{arch}", f"archivo/{int(cid)}/{y}/T{q}/{r.tipo}/{arch}"):
                if storage.existe(k):
                    z.writestr(f"documentos/{arch}", storage.leer(k)); vistos.add(arch); break
    return buf.getvalue()
