"""Facturas, resumen, impuestos y exportaciones (API v1), con la misma lógica que la app Streamlit (core.datos): qué está
por revisar (pending), qué cuenta para los modelos (approved), modelo_303 / modelo_130, el registro de cambios
(facturas_cambios) y las mismas comprobaciones de cliente (WHERE cliente_id) en cada escritura.

Una Invoice es una fila de facturas: id = rowid; issuer = la contraparte (el cliente en un ingreso, el proveedor en un
gasto); status = descartada (no es factura / ticket personal), por_revisar (pending) o confirmada; receivedAt = la fecha
del documento (la BD no guarda cuándo llegó)."""
import io
import os
import mimetypes
import re
import tempfile
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from starlette.responses import Response

import config
from api.base import ApiError, ruta, texto

PAGINA = 50
FUENTE = {"gmail": "google", "drive": "google", "email": "reenvio", "imap": "imap", "outlook": "imap", "telegram": "telegram",
          "upload": "subida", "subida": "subida", "demo": "subida"}
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def hoy() -> date:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid")).date()


def _periodo(request, defecto: tuple[int, int] | None = None) -> tuple[int, int]:
    """(año, trimestre) de ?year&q; sin ellos, el trimestre que toca presentar (o `defecto`)."""
    y, q = request.query_params.get("year"), request.query_params.get("q")
    if y is None and q is None:
        if defecto: return defecto
        from core.datos import filing_deadline
        a, t, _ = filing_deadline(hoy()); return a, t
    try: y, q = int(y), int(q)
    except (TypeError, ValueError): raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).") from None
    if not (2000 <= y <= 2100 and 1 <= q <= 4): raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).")
    return y, q


def _num(x) -> float:
    try: x = float(x)
    except (TypeError, ValueError): return 0.0
    return 0.0 if pd.isna(x) else x


def estado(r) -> str:
    if r.tipo in ("descartar", "no_factura", "duplicada"): return "descartada"   # duplicada: la misma factura ya registrada, no cuenta
    return "por_revisar" if (r.tipo == "revisar" or not r.cuadra or r.lowconf) and not r.revisada else "confirmada"


_NIF_CUENTA: dict[int, tuple[float, str]] = {}   # cid -> (cuándo, NIF del titular): caché corta para no leerlo fila a fila


def _nif_cuenta(cid: int) -> str:
    import time as _t
    hit = _NIF_CUENTA.get(cid)
    if hit and _t.time() - hit[0] < 60: return hit[1]
    from core.pipeline import db
    c = db()
    try: nif = (c.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone() or ("",))[0] or ""
    finally: c.close()
    nif = re.sub(r"[^0-9A-Z]", "", str(nif).upper())
    _NIF_CUENTA[cid] = (_t.time(), nif)
    return nif


def tipo_de(r) -> str | None:
    """Ingreso o gasto: el guardado o, si la factura quedó «por revisar» sin decidirlo, el que dicen los NIF (el titular
    como emisor = ingreso; como receptor = gasto). None si no se puede saber."""
    if r.tipo in ("ingreso", "gasto"): return r.tipo
    try: mio = _nif_cuenta(int(r.cliente_id))
    except Exception: return None  # noqa: BLE001
    limpio = lambda v: re.sub(r"[^0-9A-Z]", "", str(v or "").upper()) if isinstance(v, str) else ""
    if mio and limpio(getattr(r, "emisor_nif", "")) == mio: return "ingreso"
    if mio and limpio(getattr(r, "receptor_nif", "")) == mio: return "gasto"
    return None


def factura(r, reglas=None) -> dict:
    """Fila (de core.datos.load_client) -> Invoice del contrato."""
    from core.datos import CAT, contraparte
    from core.datos import field, guess_rate, vat_lines
    from core.deducible import pista
    ing = tipo_de(r) == "ingreso"
    base, iva, st_ = _num(r.base), _num(r.iva), estado(r)
    lineas = vat_lines(r)
    tipo_iva = max(lineas, key=lambda x: abs(x[1]))[0] if lineas else guess_rate(base, iva)
    d = {"id": str(int(r.rid)), "kind": "ingreso" if ing else "gasto", "status": st_, "issuer": contraparte(r),
         "issuerNif": str(field(r, "receptor_nif" if ing else "emisor_nif") or ""), "date": str(field(r, "fecha") or "")[:10],
         "base": round(base, 2), "vatRate": float(tipo_iva), "vat": round(iva, 2), "irpf": round(_num(r.irpf), 2), "total": round(_num(r.total), 2),
         "category": str(field(r, "categoria") or CAT.get(r.tipo, "") or ""), "source": FUENTE.get(str(field(r, "origen") or ""), "subida"),
         "receivedAt": str(field(r, "fecha") or "")[:10], "fileUrl": f"{config.api_public_url()}/invoices/{int(r.rid)}/file",
         "number": str(field(r, "numero") or ""), "autoRule": bool(_num(field(r, "por_regla")))}
    motivo = field(r, "motivo")
    if motivo and st_ != "confirmada":
        from core.motor import motivo_usuario
        texto = motivo_usuario(str(motivo), str(r.tipo), str(field(r, "emisor_nif") or ""), str(field(r, "receptor_nif") or ""))
        if texto: d["reason"] = texto
    if r.tipo == "duplicada": d["reason"] = "duplicada"
    if reglas is None:
        from core.deducible import cargar
        from core.pipeline import db
        c = db()
        try: reglas = cargar(c)
        finally: c.close()
    d["deductible"] = pista(r, reglas)
    return d


def _tabla(cid: int) -> pd.DataFrame:
    from core.datos import load_client
    return load_client(cid)[1]


def _fila(cid: int, rid) -> pd.Series:
    """Una factura de la cuenta: una consulta por su rowid (antes se cargaban todas para quedarse con una)."""
    from core import consultas
    from core.pipeline import db
    try: rid = int(rid)
    except (TypeError, ValueError): raise ApiError(404, "not_found", "No encontramos esa factura.") from None
    c = db()
    try: r = consultas.una(c, cid, rid)
    finally: c.close()
    if r is None: raise ApiError(404, "not_found", "No encontramos esa factura.")
    return r


def con_nif(cid: int) -> None:
    """Sin el NIF/CIF del negocio no se sabe qué es ingreso o gasto: antes hay que completarlo (PATCH /me)."""
    from core.pipeline import db
    c = db()
    try: nif = (c.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone() or (None,))[0]
    finally: c.close()
    if not nif: raise ApiError(409, "nif_required", "Antes, añade el NIF/CIF de tu negocio en Ajustes.")


# ---------- resumen ----------
@ruta()
def resumen(request, u, _b):
    from core.datos import approved, modelo_130, modelo_303, pending, plazo, quarter_totals
    cid = u["cliente_id"]
    y, q = _periodo(request)
    t = _tabla(cid)
    tq = t[(t.anio == y) & (t.trimestre == q)]
    ok = approved(tq)
    iva = 0.0 if _exento(cid) else float(modelo_303(ok))
    m130 = modelo_130(t, y, q, cliente_id=cid)
    irpf = float(m130["to_pay"]) if m130 else 0.0
    tot = quarter_totals(ok)
    return {"quarter": {"year": y, "q": q, "deadline": plazo(y, q).isoformat()}, "today": hoy().isoformat(),
            "setAside": round(max(iva, 0.0) + irpf, 2), "vatDue": round(iva, 2), "irpfDue": round(irpf, 2),
            "income": round(tot["ingresos"], 2), "expenses": round(tot["gastos"], 2),
            "invoiceCount": int(tq.tipo.isin(["ingreso", "gasto", "revisar"]).sum()), "toReview": int(len(pending(tq[tq.tipo != "duplicada"])))}


@ruta()
def uso(request, u, _b):
    """Facturas de este mes frente al tope del plan (core.pipeline.uso_mensual): {usadas, limite, pct}, y además el desglose por
    fuente de las facturas válidas (ingreso, gasto o por revisar; no las descartadas, duplicadas ni las que no son facturas):
    {plan, limits: {mes}, month: {total, manual, drive, gmail, telegram, email}, all: {...}}. 'month' = entradas este mes natural
    (Europe/Madrid) según la fecha de alta; las facturas de antes de guardar esa fecha solo cuentan en 'all'. Solo lectura (demo
    incluida); el cliente sale siempre de la sesión, nunca de la URL."""
    from core.ia_limites import _plan
    from core.pipeline import _mes_madrid, db, uso_mensual
    cid = u["cliente_id"]
    out = uso_mensual(cid)
    c = db()
    try:
        filas = c.execute("SELECT origen, alta FROM facturas WHERE cliente_id=? AND tipo IN ('ingreso','gasto','revisar')", (int(cid),)).fetchall()
        plan = _plan(c, cid)
        import time as _t
        try: releidas = int(c.execute("SELECT count(*) FROM facturas_cambios WHERE cliente_id=? AND accion='releida' AND ts>=?",
                                      (int(cid), _t.time() - (_t.time() % 86400))).fetchone()[0])   # mismo día UTC que el tope
        except Exception: c.rollback(); releidas = 0  # noqa: BLE001  (tabla aún sin crear)
    finally: c.close()
    mes, vacio = _mes_madrid(), lambda: dict.fromkeys(("total", "manual", "drive", "gmail", "telegram", "email"), 0)  # noqa: E731
    month, todo = vacio(), vacio()
    for origen, alta in filas:
        f = FUENTE_USO.get(str(origen or "").lower(), "email")
        for d in ([todo, month] if alta and _mes_de(alta) == mes else [todo]):
            d["total"] += 1; d[f] += 1
    # «Volver a leer» (Pro): su propio tope diario; no cuenta en las facturas del mes
    return {**out, "plan": plan, "limits": {"mes": out["limite"]}, "month": month, "all": todo,
            "rereads": {"today": releidas, "limit": RELEER_MAX_DIA}}


FUENTE_USO = {"upload": "manual", "drive": "drive", "gmail": "gmail", "telegram": "telegram"}   # email, imap, outlook: 'email'


def _mes_de(alta: str) -> str | None:
    from zoneinfo import ZoneInfo
    try: return datetime.fromisoformat(str(alta).replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Madrid")).strftime("%Y-%m")
    except ValueError: return None


def _exento(cid: int) -> bool:
    from core.pipeline import db
    c = db()
    try: return (c.execute("SELECT regimen_iva FROM clientes WHERE id=?", (int(cid),)).fetchone() or ("general",))[0] == "exento"
    finally: c.close()


# ---------- facturas ----------
def _entero(p, k: str, lo: int, hi: int, code: str, msg: str) -> int | None:
    if not p.get(k): return None
    try: v = int(p[k])
    except ValueError: raise ApiError(400, code, msg) from None
    if not lo <= v <= hi: raise ApiError(400, code, msg)
    return v


@ruta()
def lista(request, u, _b):
    """GET /invoices?status&kind&from&to&year&quarter&q&sort&limit&cursor -> {items, next, total}. Filtra, busca (texto del
    documento, nombres, número y NIF normalizado), ordena y pagina en SQL (core.consultas): solo viaja la página pedida.
    sort: date_desc (por defecto), date_asc, amount_desc, amount_asc. limit: 1-200 (50 por defecto)."""
    from core import consultas
    from core.deducible import cargar
    from core.pipeline import db
    p = request.query_params
    if p.get("status") and p["status"] not in ("confirmada", "por_revisar", "descartada"): raise ApiError(400, "invalid_status", "Estado no válido.")
    if p.get("kind") and p["kind"] not in ("ingreso", "gasto"): raise ApiError(400, "invalid_kind", "Tipo no válido.")
    for k in ("from", "to"):
        if p.get(k) and not _ISO.match(p[k]): raise ApiError(400, "invalid_date", "Fecha no válida (AAAA-MM-DD).")
    sort = p.get("sort") or "date_desc"
    if sort not in consultas.ORDEN: raise ApiError(400, "invalid_sort", "Orden no válido: date_desc, date_asc, amount_desc, amount_asc, number_asc o number_desc.")
    year = _entero(p, "year", 2000, 2100, "invalid_period", "Año no válido.")
    quarter = _entero(p, "quarter", 1, 4, "invalid_period", "Trimestre no válido (1 a 4).")
    limit = _entero(p, "limit", 1, consultas.MAX_PAGINA, "invalid_limit", "Tamaño de página no válido (1 a 200).") or PAGINA
    desde = _entero(p, "cursor", 0, 10**7, "invalid_cursor", "Cursor no válido.") or 0
    c = db()
    try:
        t, total = consultas.pagina(c, u["cliente_id"], sort=sort, limit=limit, offset=desde, status=p.get("status") or None,
                                    kind=p.get("kind") or None, desde=p.get("from") or None, hasta=p.get("to") or None,
                                    year=year, quarter=quarter, q=texto(p.get("q"), 100) or None)
        regs = cargar(c)
    finally:
        c.close()
    out = {"items": [factura(r, regs) for _, r in t.iterrows()], "total": total}
    if desde + limit < total: out["next"] = str(desde + limit)
    return out


@ruta()
def periodos(request, u, _b):
    """GET /invoices/periods -> [{year, q, n}]: trimestres con facturas (no descartadas), para los selectores de periodo sin
    descargar todas las facturas."""
    from core import consultas
    from core.pipeline import db
    c = db()
    try: return consultas.periodos(c, u["cliente_id"])
    finally: c.close()


ORIGEN_ES = {"gmail": "Gmail", "drive": "Google Drive", "email": "Reenvío por correo", "imap": "Buzón de correo", "outlook": "Buzón de correo",
             "telegram": "Telegram", "upload": "Subida manual", "subida": "Subida manual", "demo": "Ejemplo"}


@ruta()
def una(request, u, _b):
    """GET /invoices/{id}: la factura y, en detail, lo que se ve al abrirla: las dos partes con sus NIF (en la lista no se
    enseñan), número, archivo, origen, cuándo entró, si está revisada, el desglose de IVA y el texto del documento."""
    from core import textos
    from core.pipeline import db
    from core.datos import field, vat_lines
    cid = u["cliente_id"]
    r = _fila(cid, request.path_params["id"])
    d = factura(r)
    c = db()
    try: t = textos.original(c, cid, int(r.rid))
    finally: c.close()
    arch = str(field(r, "archivo") or "")
    d["detail"] = {
        "number": str(field(r, "numero") or ""), "issuerName": str(field(r, "emisor_nombre") or ""), "issuerNif": str(field(r, "emisor_nif") or ""),
        "recipientName": str(field(r, "receptor_nombre") or ""), "recipientNif": str(field(r, "receptor_nif") or ""),
        "fileName": re.sub(r"^[a-z]+_[0-9a-f]{8}_", "", arch), "origin": ORIGEN_ES.get(str(field(r, "origen") or ""), "Subida manual"),
        "addedAt": str(field(r, "alta") or "") or None, "reviewed": bool(r.revisada), "confidence": round(_num(field(r, "confianza")), 2) or None,
        "vatLines": [{"rate": float(t_), "base": round(_num(b_), 2), "vat": round(_num(v_), 2)} for t_, b_, v_ in (vat_lines(r) or [])],
        "rectifies": str(field(r, "factura_rectificada") or "") or None,
        "text": (t[0][:4000] if t else None), "textSource": (t[1] if t else None)}
    return d


@ruta()
def fichero(request, u, _b):
    from core import storage
    r = _fila(u["cliente_id"], request.path_params["id"])
    cid, arch = int(u["cliente_id"]), str(r.archivo or "")
    claves = [f"sync/{cid}/{arch}"] + ([f"archivo/{cid}/{int(r.anio)}/T{int(r.trimestre)}/{r.tipo}/{arch}"] if _num(r.anio) and _num(r.trimestre) else [])
    clave = next((k for k in claves if arch and storage.existe(k)), None)
    if not clave: raise ApiError(404, "file_not_found", "El documento original ya no está guardado.")
    tipo = mimetypes.guess_type(arch)[0] or "application/octet-stream"
    ver = (tipo == "application/pdf" or tipo.startswith("image/")) and request.query_params.get("download") != "1"   # ?download=1: descargar
    nombre = re.sub(r'["\\\r\n]', "", re.sub(r"^[a-z]+_[0-9a-f]{8}_", "", arch))
    return Response(storage.leer(clave), media_type=tipo, headers={
        "Content-Disposition": f'{"inline" if ver else "attachment"}; filename="{nombre}"', "X-Content-Type-Options": "nosniff",
        **({} if tipo == "application/pdf" else {"Content-Security-Policy": "sandbox"}),   # con sandbox, Chrome DESCARGA el PDF en vez de abrirlo
        "Cache-Control": "private, max-age=300"})


def _editar(cid: int, rid: int, b: dict, revisar: bool) -> None:
    """Aplica los campos del contrato (kind, issuer, issuerNif, date, base, vat, irpf, total) y, con revisar, la marca
    revisada. Recalcula 'cuadra' y deja constancia en facturas_cambios."""
    from core.pipeline import db
    from core.datos import _audit, _fila as fila_audit, amounts_ok, invalidate
    r = _fila(cid, rid)
    tipo = b.get("kind") or tipo_de(r) or r.tipo   # sin «kind»: el que ya dicen los NIF (lo que la app enseña)
    if "kind" in b and tipo not in ("ingreso", "gasto"): raise ApiError(400, "invalid_kind", "Elige ingreso o gasto.")
    if revisar and tipo not in ("ingreso", "gasto"): raise ApiError(400, "kind_required", "Indica si es un ingreso o un gasto.")
    ing = tipo == "ingreso"
    sets = {"tipo": tipo}
    if "issuer" in b: sets["receptor_nombre" if ing else "emisor_nombre"] = texto(b["issuer"], 200)
    if "issuerNif" in b: sets["receptor_nif" if ing else "emisor_nif"] = texto(b["issuerNif"], 20).upper().replace("-", "").replace(" ", "")
    if "date" in b:
        if not _ISO.match(str(b["date"] or "")): raise ApiError(400, "invalid_date", "Fecha no válida (AAAA-MM-DD).")
        d = date.fromisoformat(b["date"])
        sets.update(fecha=d.isoformat(), anio=d.year, trimestre=(d.month - 1) // 3 + 1)
    importes = {}
    for k, col in (("base", "base"), ("vat", "iva"), ("irpf", "irpf"), ("total", "total")):
        if k in b:
            try: importes[col] = round(float(b[k]), 2)
            except (TypeError, ValueError): raise ApiError(400, "invalid_amount", "Importe no válido.") from None
    sets.update(importes)
    vals = {c: importes.get(c, _num(getattr(r, c))) for c in ("base", "iva", "irpf", "total")}
    sets["cuadra"] = int(amounts_ok(vals["base"], vals["iva"], vals["irpf"], vals["total"]))
    if revisar: sets["revisada"] = 1
    c = db()
    try:
        antes = fila_audit(c, cid, rid)
        c.execute(f"UPDATE facturas SET {', '.join(k + '=?' for k in sets)} WHERE rowid=? AND cliente_id=?", (*sets.values(), int(rid), int(cid)))
        despues = fila_audit(c, cid, rid)
        if antes != despues:
            _audit(c, cid, rid, "confirmada" if revisar else "editada", {k: v for k, v in (antes or {}).items() if (despues or {}).get(k) != v},
                   {k: v for k, v in (despues or {}).items() if (antes or {}).get(k) != v})
        if b.get("learn", True) is not False: _aprender(c, cid, rid, b, antes, despues)
        c.commit()
    finally:
        c.close()
    invalidate()


def _aprender(c, cid: int, rid: int, b: dict, antes: dict | None, despues: dict | None) -> None:
    """Si el usuario cambió ingreso/gasto o el nombre/NIF de la otra parte, se recuerda para sus próximas facturas
    (core.reglas). No hace commit."""
    cambio_tipo = bool(antes and despues and antes.get("tipo") != despues.get("tipo"))
    if not (cambio_tipo or "issuer" in b or "issuerNif" in b): return
    f = c.execute("SELECT tipo, emisor_nif, emisor_nombre, receptor_nif, receptor_nombre FROM facturas WHERE rowid=? AND cliente_id=?",
                  (int(rid), int(cid))).fetchone()
    if not f or f[0] not in ("ingreso", "gasto"): return
    from core import reglas
    d = dict(zip(("tipo", "emisor_nif", "emisor_nombre", "receptor_nif", "receptor_nombre"), f))
    nif, nombre = reglas.otra_parte(f[0], d)
    reglas.guardar(c, cid, nif, nombre, f[0])


RELEER_MAX_PETICION = 20   # facturas por petición
RELEER_MAX_DIA = 20        # facturas releídas por cuenta y día (cuesta IA): contadas en facturas_cambios
CONF_REVISAR = 0.85        # = core.datos.CONF_MIN


@ruta(escribe=True)
def releer(request, u, b):
    """POST /invoices/reread {ids}: vuelve a leer con el escáner de hoy las facturas POR REVISAR (solo plan Pro), como mucho
    RELEER_MAX_PETICION por petición y RELEER_MAX_DIA al día. En segundo plano, de 3 en 3; cada una guarda la lectura
    anterior hasta que la nueva está guardada (core.pipeline.releer). Las demás (confirmadas, de otra cuenta) se ignoran."""
    import threading, time
    from core import uso
    from core.google_oauth import es_pro
    from core.pipeline import db
    from core.datos import _audit
    ids = b.get("ids")
    if not isinstance(ids, list) or not ids: raise ApiError(400, "invalid_ids", "Indica las facturas que quieres volver a leer.")
    if len(ids) > RELEER_MAX_PETICION:
        raise ApiError(400, "too_many", f"Como mucho {RELEER_MAX_PETICION} facturas a la vez.")
    try: ids = list(dict.fromkeys(int(x) for x in ids))
    except (TypeError, ValueError): raise ApiError(400, "invalid_ids", "Indica las facturas que quieres volver a leer.") from None
    cid = int(u["cliente_id"])
    c = db()
    try:
        uso.empezar_prueba_si_toca(c, cid)   # misma resolución de plan que GET /me y las fuentes (api.fuentes._exigir_pro)
        if not es_pro(c, cid): raise ApiError(403, "plan_required", "Volver a leer facturas es del plan Pro.")
        hoy = time.time() - (time.time() % 86400)   # día UTC
        try: usadas = int(c.execute("SELECT count(*) FROM facturas_cambios WHERE cliente_id=? AND accion='releida' AND ts>=?", (cid, hoy)).fetchone()[0])
        except Exception: c.rollback(); usadas = 0  # noqa: BLE001  (tabla aún sin crear)
        quedan = RELEER_MAX_DIA - usadas
        if quedan <= 0: raise ApiError(429, "reread_limit", f"Hoy ya has vuelto a leer {RELEER_MAX_DIA} facturas. Mañana podrás seguir.")
        marcas = ",".join("?" * len(ids))
        filas = c.execute(f"SELECT rowid, tipo, revisada, cuadra, confianza FROM facturas WHERE cliente_id=? AND rowid IN ({marcas})",
                          (cid, *ids)).fetchall()
        elegibles = [int(r[0]) for r in filas if not r[2] and r[1] not in ("descartar", "no_factura", "duplicada")
                     and (r[1] == "revisar" or not r[3] or float(r[4] or 0) < CONF_REVISAR)][:quedan]
        if not elegibles: raise ApiError(409, "not_in_review", "Solo se pueden volver a leer las facturas por revisar.")
        for rid in elegibles: _audit(c, cid, rid, "releida", None, None)   # reserva el cupo del día ya
        c.commit()
    finally:
        c.close()

    def trabajo():
        from concurrent.futures import ThreadPoolExecutor
        from core import pipeline
        def una(rid):
            con = db()
            try: pipeline.releer(con, cid, rid)
            except Exception as e:  # noqa: BLE001  (la lectura anterior se queda como estaba)
                import logging; logging.getLogger("releer").warning("releer %s: %s", rid, type(e).__name__)
            finally: con.close()
        with ThreadPoolExecutor(3, thread_name_prefix="releer") as ex: list(ex.map(una, elegibles))
    if os.getenv("FACTURAS_TESTING") == "1": trabajo()   # en pruebas, en el acto
    else: threading.Thread(target=trabajo, daemon=True, name=f"releer-{cid}").start()
    n = len(elegibles)
    return {"ok": True, "accepted": n, "skipped": len(ids) - n, "remainingToday": quedan - n,
            "message_es": f"Volviendo a leer {n} {'factura' if n == 1 else 'facturas'}. Aparecerán actualizadas en unos minutos."}


@ruta()
def avisos_lista(request, u, _b):
    """GET /notifications: avisos sin leer (los 5 últimos) y si quiere el correo tras cada escaneo automático."""
    from core import avisos
    from core.pipeline import db
    c = db()
    try: return {"items": avisos.sin_leer(c, u["cliente_id"]), "prefs": {"email": avisos.correo_activo(c, u["cliente_id"])}}
    finally: c.close()


@ruta(escribe=True)
def avisos_leido(request, u, b):
    """POST /notifications/read {id?}: marca uno (o todos) como leído."""
    from core import avisos
    from core.pipeline import db
    c = db()
    try: n = avisos.leido(c, u["cliente_id"], (b or {}).get("id")); c.commit(); return {"ok": True, "read": n}
    finally: c.close()


@ruta(escribe=True)
def avisos_prefs(request, u, b):
    """PATCH /notifications/prefs {email}: correo al usuario tras cada escaneo automático con facturas nuevas."""
    from core.pipeline import db
    if not isinstance((b or {}).get("email"), bool): raise ApiError(400, "invalid_email_pref", "Indica sí o no.")
    c = db()
    try: c.execute("UPDATE clientes SET aviso_email=? WHERE id=?", (int(b["email"]), int(u["cliente_id"]))); c.commit(); return {"ok": True, "email": b["email"]}
    finally: c.close()


@ruta()
def reglas_lista(request, u, _b):
    """GET /rules: lo aprendido de tus correcciones."""
    from core import reglas
    from core.pipeline import db
    c = db()
    try: return {"items": reglas.lista(c, u["cliente_id"])}
    finally: c.close()


@ruta(escribe=True)
def reglas_borrar(request, u, _b):
    """DELETE /rules/{id}"""
    from core import reglas
    from core.pipeline import db
    c = db()
    try:
        if not reglas.borrar(c, u["cliente_id"], request.path_params["id"]): raise ApiError(404, "not_found", "No encontramos esa regla.")
        c.commit(); return {"ok": True}
    finally: c.close()


@ruta(escribe=True)
def deducible_poner(request, u, b):
    """POST /invoices/{id}/deducible {level: deducible|50|no|null}: el usuario marca el gasto. null vuelve a la regla.
    No cambia los modelos: es una estimación."""
    from core.deducible import NIVELES
    from core.pipeline import db
    from core.datos import invalidate
    if "level" not in b: raise ApiError(400, "invalid_level", "Elige deducible, 50 % o no deducible.")
    nivel = b.get("level")
    if nivel in ("", None): nivel = None
    elif nivel not in NIVELES: raise ApiError(400, "invalid_level", "Elige deducible, 50 % o no deducible.")
    cid = u["cliente_id"]
    rid = int(_fila(cid, request.path_params["id"]).rid)
    fila = _fila(cid, rid)
    if str(fila.tipo) != "gasto": raise ApiError(400, "not_expense", "Solo se marca en los gastos.")
    c = db()
    try:
        c.execute("UPDATE facturas SET deducible=? WHERE rowid=? AND cliente_id=?", (nivel, rid, int(cid)))
        c.commit()
    finally: c.close()
    invalidate()
    return factura(_fila(cid, rid))


@ruta(escribe=True)
def editar(request, u, b):
    rid = int(_fila(u["cliente_id"], request.path_params["id"]).rid)
    _editar(u["cliente_id"], rid, b, revisar=False)
    return factura(_fila(u["cliente_id"], rid))


@ruta(escribe=True)
def confirmar(request, u, b):
    rid = int(_fila(u["cliente_id"], request.path_params["id"]).rid)
    _editar(u["cliente_id"], rid, b, revisar=True)
    return factura(_fila(u["cliente_id"], rid))


def _borrar(cid: int, ids) -> int:
    """Borra facturas de la cuenta (solo las suyas). El cupo del mes no se devuelve: cuenta lo leído, no lo guardado."""
    from core.pipeline import db
    from core.datos import invalidate
    try: ids = sorted({int(x) for x in ids})
    except (TypeError, ValueError): raise ApiError(400, "invalid_ids", "Indica las facturas que quieres borrar.") from None
    if not ids or len(ids) > 500: raise ApiError(400, "invalid_ids", "Indica entre 1 y 500 facturas.")
    c = db()
    try:
        from core import textos
        n, archivos = 0, []
        for rid in ids:
            r = c.execute("SELECT archivo FROM facturas WHERE rowid=? AND cliente_id=?", (rid, int(cid))).fetchone()
            if not r: continue
            n += c.execute("DELETE FROM facturas WHERE rowid=? AND cliente_id=?", (rid, int(cid))).rowcount or 0
            textos.borrar(c, cid, [rid])   # su texto guardado se va con ella
            if r[0]: archivos.append(r[0])
        c.commit()
    finally:
        c.close()
    _descartar_ficheros(cid, archivos)
    invalidate()
    return n


def _descartar_ficheros(cid: int, archivos: list) -> None:
    """El documento borrado no vuelve en el próximo escaneo: se marca descartado en sync/<cliente>/ (como un «no es factura»),
    y si vino de Drive también por el id del fichero (integrations.google_sync.drive_borrado): renombrado o exportado de nuevo, igual."""
    from core import storage
    from integrations.google_sync import drive_borrado, id_drive
    for a in archivos:
        try:
            if storage.existe(id_drive(cid, a)): storage.marcar_descartado(drive_borrado(cid, storage.leer(id_drive(cid, a)).decode()))
        except Exception:  # noqa: BLE001  (documento de antes de guardar el id: queda el descarte por nombre)
            pass
    for a in archivos:
        k = f"sync/{int(cid)}/{a}"
        try:
            storage.marcar_descartado(k)
            if storage.existe(k): storage.borrar(k)
        except Exception:  # noqa: BLE001  (nombre raro o almacenamiento no disponible: la fila ya está borrada)
            pass


@ruta(escribe=True)
def mover_a_no_detectadas(request, u, _b):
    """POST /invoices/{id}/move-to-undetected: «No es una factura mía»: sale de Facturas y queda en No detectadas (con su
    copia, para poder restaurarla), con el motivo «La quitaste de Facturas». No vuelve en el próximo escaneo."""
    from core import storage
    from core.no_detectadas import registrar_descartado
    cid = u["cliente_id"]
    r = _fila(cid, request.path_params["id"])
    arch = str(r.archivo or "")
    datos = None
    for k in [f"sync/{int(cid)}/{arch}"] + ([f"archivo/{int(cid)}/{int(r.anio)}/T{int(r.trimestre)}/{r.tipo}/{arch}"] if _num(r.anio) and _num(r.trimestre) else []):
        try:
            if arch and storage.existe(k): datos = storage.leer(k); break
        except Exception:  # noqa: BLE001
            pass
    origen = str(r.origen or "upload")
    src = {"gmail": "gmail", "drive": "drive", "telegram": "telegram", "upload": "upload", "subida": "upload"}.get(origen, "email")
    nd = registrar_descartado(cid, src, re.sub(r"^[a-z]+_[0-9a-f]{8}_", "", arch) or "documento", "La quitaste de Facturas.", "movida", data=datos)
    if (_b or {}).get("learn", True) is not False and r.tipo in ("ingreso", "gasto"):   # las próximas de esa parte, también a No detectadas
        from core import reglas
        from core.pipeline import db
        from core.datos import field
        nif, nombre = (field(r, "receptor_nif"), field(r, "receptor_nombre")) if r.tipo == "ingreso" else (field(r, "emisor_nif"), field(r, "emisor_nombre"))
        c = db()
        try: reglas.guardar(c, cid, nif, nombre, "no_detectada"); c.commit()
        finally: c.close()
    _borrar(cid, [int(r.rid)])
    return {"ok": True, "undetectedId": str(nd), "hasFile": datos is not None}


@ruta(escribe=True)
def borrar(request, u, _b):
    rid = int(_fila(u["cliente_id"], request.path_params["id"]).rid)
    return {"ok": True, "deleted": _borrar(u["cliente_id"], [rid])}


@ruta(escribe=True)
def borrar_varias(request, u, b):
    ids = b.get("ids")
    if not isinstance(ids, list): raise ApiError(400, "invalid_ids", "Indica las facturas que quieres borrar.")
    return {"ok": True, "deleted": _borrar(u["cliente_id"], ids)}


@ruta(escribe=True)
def descartar(request, u, _b):
    from core.datos import no_es_factura
    rid = int(_fila(u["cliente_id"], request.path_params["id"]).rid)
    no_es_factura(u["cliente_id"], rid)
    return factura(_fila(u["cliente_id"], rid))


@ruta(escribe=True)
def a_revisar(request, u, _b):
    """POST /invoices/{id}/review: una factura ya confirmada vuelve a «por revisar» sin perder si es ingreso o gasto
    (confianza 0 y sin revisar: deja de contar en los impuestos hasta que se confirme otra vez)."""
    from core.pipeline import db
    from core.datos import _audit, _fila as fila_audit, invalidate
    cid = u["cliente_id"]
    r = _fila(cid, request.path_params["id"])
    if r.tipo not in ("ingreso", "gasto", "revisar"): raise ApiError(409, "not_reviewable", "Esta factura no se puede pasar a revisión.")
    c = db()
    try:
        antes = fila_audit(c, cid, int(r.rid))
        c.execute("UPDATE facturas SET revisada=0, confianza=0, motivo=? WHERE rowid=? AND cliente_id=?",
                  ("La pasaste a revisión", int(r.rid), int(cid)))
        _audit(c, cid, int(r.rid), "a revisar", {"revisada": (antes or {}).get("revisada")}, {"revisada": 0}); c.commit()
    finally:
        c.close()
    invalidate()
    return factura(_fila(cid, int(r.rid)))


@ruta(escribe=True)
def recuperar(request, u, _b):
    """Deshacer «No es factura»: vuelve a la bandeja de revisión (como «Sí es una factura» de la app)."""
    from core.pipeline import db
    from core.datos import _audit, es_factura, invalidate
    cid = u["cliente_id"]
    r = _fila(cid, request.path_params["id"])
    if r.tipo == "no_factura": es_factura(cid, int(r.rid))
    elif r.tipo == "descartar":
        c = db()
        try:
            c.execute("UPDATE facturas SET tipo='revisar', revisada=0 WHERE rowid=? AND cliente_id=?", (int(r.rid), int(cid)))
            _audit(c, cid, int(r.rid), "recuperada", {"tipo": "descartar"}, {"tipo": "revisar"}); c.commit()
        finally: c.close()
        invalidate()
    return factura(_fila(cid, int(r.rid)))


@ruta(escribe=True, multipart=True)
def subir(request, u, b):
    """+ Subir: mismos límites que la app (core.subidas.cupo: por mes según el plan, por hora y por lote) y mismo pipeline."""
    from core import auth
    from core.pipeline import ingest_file
    from api.base import db_path
    from core.datos import invalidate
    from core.subidas import MAX_LOTE_BYTES, _registrar, accepted, cupo, safe_name
    cid = u["cliente_id"]
    con_nif(cid)
    files = b.get("files") or []
    if not files: raise ApiError(400, "no_files", "Elige al menos un archivo.")
    libres, _, _, why = cupo(cid, auth.get_plan(u["id"], db=db_path()) or "free")
    if libres <= 0: raise ApiError(429, "upload_limit", why or "Has llegado al límite de subidas.")
    if sum(len(d) for _, d in files[:libres]) > MAX_LOTE_BYTES:
        raise ApiError(413, "batch_too_large", f"El lote pesa más de {MAX_LOTE_BYTES // 1048576} MB: súbelo en varias veces.")
    items, saltados, n = [], [], 0
    for nombre, datos in files[:libres]:
        nombre = safe_name(nombre)
        if not accepted(nombre, len(datos)):
            saltados.append({"name": nombre, "reason": "Formato no admitido o archivo vacío / de más de 15 MB."}); continue
        tmp = Path(tempfile.mkdtemp()) / nombre
        try:
            tmp.write_bytes(datos)
            r = ingest_file(cid, tmp, origen="upload"); n += 1
        finally:
            tmp.unlink(missing_ok=True)
        if r.get("factura_id"): items.append(int(r["factura_id"]))
        elif r.get("estado") != "ok": saltados.append({"name": nombre, "reason": r.get("motivo") or r.get("estado")})
    for nombre, _ in files[libres:]: saltados.append({"name": safe_name(nombre), "reason": why or "Límite de subidas de este lote."})
    if n: _registrar(cid, n)
    invalidate()
    t = _tabla(cid)
    return {"items": [factura(r) for _, r in t[t.rid.isin(items)].iterrows()], "skipped": saltados}


# ---------- impuestos ----------
CASILLAS_303 = ((4, "01", "03"), (10, "04", "06"), (21, "07", "09"))


def _modelos(cid: int, y: int, q: int) -> list[dict]:
    from core.datos import aplica_130, approved, plazo, vat_by_rate
    t = _tabla(cid)
    trimestre = {"year": y, "q": q, "deadline": plazo(y, q).isoformat()}
    hechos = _presentados(cid, y, q)
    out = []
    if not _exento(cid):
        by = vat_by_rate(approved(t[(t.anio == y) & (t.trimestre == q)]))
        cajas = []
        for rt, cb, cc in CASILLAS_303:
            cajas += [{"box": cb, "label": f"Régimen general: base imponible al {rt} %", "value": round(by[rt][0], 2)},
                      {"box": cc, "label": f"Régimen general: cuota al {rt} %", "value": round(by[rt][1], 2)}]
        devengado = round(sum(v[1] for v in by.values()), 2)
        base_ded, deducible = round(sum(v[2] for v in by.values()), 2), round(sum(v[3] for v in by.values()), 2)
        res = round(devengado - deducible, 2)
        cajas += [{"box": "27", "label": "Total cuota devengada", "value": devengado},
                  {"box": "28", "label": "IVA deducible en operaciones interiores corrientes: base", "value": base_ded},
                  {"box": "29", "label": "IVA deducible en operaciones interiores corrientes: cuota", "value": deducible},
                  {"box": "45", "label": "Total a deducir", "value": deducible},
                  {"box": "46", "label": "Resultado régimen general", "value": res},
                  {"box": "71", "label": "Resultado de la liquidación", "value": res}]
        out.append({"model": "303", "quarter": trimestre, "result": res, "boxes": cajas, "filed": "303" in hechos})
    if aplica_130(cid):
        ytd = approved(t[(t.anio == y) & (t.trimestre <= q)])
        ing = round(float(ytd[ytd.tipo == "ingreso"].base.sum()), 2)
        gas = round(float(ytd[ytd.tipo == "gasto"].base.sum()), 2)
        from core.datos import modelo_130
        m = {k: float(v) for k, v in (modelo_130(t, y, q, cliente_id=cid) or {"paid": 0.0, "withheld": 0.0, "to_pay": 0.0}).items()}   # numpy -> JSON
        rend = round(ing - gas, 2); veinte = round(max(0.0, 0.2 * rend), 2)
        cajas = [{"box": "01", "label": "Ingresos computables (desde el 1 de enero)", "value": ing},
                 {"box": "02", "label": "Gastos fiscalmente deducibles (desde el 1 de enero)", "value": gas},
                 {"box": "03", "label": "Rendimiento neto", "value": rend},
                 {"box": "04", "label": "20 % del rendimiento neto", "value": veinte},
                 {"box": "05", "label": "Pagos fraccionados de trimestres anteriores", "value": round(m["paid"], 2)},
                 {"box": "06", "label": "Retenciones e ingresos a cuenta", "value": round(m["withheld"], 2)},
                 {"box": "07", "label": "Pago fraccionado previo del trimestre", "value": round(veinte - m["paid"] - m["withheld"], 2)}]
        out.append({"model": "130", "quarter": trimestre, "result": round(m["to_pay"], 2), "boxes": cajas, "filed": "130" in hechos})
    return out


def _presentados_con():
    from core.pipeline import db
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS modelos_presentados (cliente_id INTEGER NOT NULL, modelo TEXT NOT NULL, anio INTEGER NOT NULL, "
              "trimestre INTEGER NOT NULL, presentado INTEGER NOT NULL, ts REAL, PRIMARY KEY (cliente_id, modelo, anio, trimestre))")
    return c


def _presentados(cid: int, y: int, q: int) -> set:
    c = _presentados_con()
    try:
        return {r[0] for r in c.execute("SELECT modelo FROM modelos_presentados WHERE cliente_id=? AND anio=? AND trimestre=? AND presentado=1",
                                        (int(cid), y, q)).fetchall()}
    finally: c.close()


@ruta()
def impuestos(request, u, _b):
    y, q = _periodo(request)
    return _modelos(u["cliente_id"], y, q)


@ruta(escribe=True)
def presentado(request, u, b):
    import time
    modelo = request.path_params["model"]
    if modelo not in ("303", "130"): raise ApiError(404, "not_found", "Ese modelo no existe.")
    try: y, q, hecho = int(b.get("year")), int(b.get("q")), bool(b.get("filed"))
    except (TypeError, ValueError): raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).") from None
    if not (2000 <= y <= 2100 and 1 <= q <= 4): raise ApiError(400, "invalid_period", "Indica el año y el trimestre (1 a 4).")
    c = _presentados_con()
    try:
        c.execute("""INSERT INTO modelos_presentados (cliente_id, modelo, anio, trimestre, presentado, ts) VALUES (?,?,?,?,?,?)
                     ON CONFLICT (cliente_id, modelo, anio, trimestre) DO UPDATE SET presentado=excluded.presentado, ts=excluded.ts""",
                  (int(u["cliente_id"]), modelo, y, q, int(hecho), time.time()))
        c.commit()
    finally: c.close()
    m = next((x for x in _modelos(u["cliente_id"], y, q) if x["model"] == modelo), None)
    if not m: raise ApiError(404, "not_applicable", "Este modelo no se aplica a tu negocio.")
    return m


# ---------- exportaciones ----------
def _seguro(df: pd.DataFrame) -> pd.DataFrame:
    """Texto que empieza por = + - @ (o tab/CR) con ' delante: ni Excel ni otras hojas lo ejecutan como fórmula."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_numeric_dtype(out[col]) or pd.api.types.is_bool_dtype(out[col]): continue
        out[col] = out[col].map(lambda v: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v)
    return out


@ruta()
def exportar(request, u, _b):
    from core import storage
    from core.datos import approved, csv_safe
    cid = u["cliente_id"]
    y, q = _periodo(request)
    fmt = request.query_params.get("format", "csv")
    t = _tabla(cid)
    ok = approved(t[(t.anio == y) & (t.trimestre == q)])
    tabla = ok.drop(columns=["rid", "lowconf"], errors="ignore")
    nombre = f"cuadrano_{y}T{q}"
    if fmt == "csv":
        return Response(csv_safe(tabla), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{nombre}.csv"'})
    if fmt == "xlsx":
        buf = io.BytesIO(); _seguro(tabla).to_excel(buf, index=False, sheet_name=f"{y}T{q}")
        return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{nombre}.xlsx"'})
    if fmt == "zip":
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(f"{nombre}.csv", csv_safe(tabla))
            for r in ok.itertuples():
                arch = str(r.archivo or "")
                for k in (f"sync/{cid}/{arch}", f"archivo/{cid}/{y}/T{q}/{r.tipo}/{arch}"):
                    if arch and storage.existe(k):
                        z.writestr(f"documentos/{arch}", storage.leer(k)); break
        return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{nombre}.zip"'})
    if fmt == "pdf":
        raise ApiError(400, "format_unavailable", "El PDF estará disponible pronto. Mientras, descarga el CSV o el Excel.")
    raise ApiError(400, "invalid_format", "Formato no válido: csv, xlsx o zip.")
