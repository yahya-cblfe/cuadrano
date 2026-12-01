"""Plazos de presentación (303, 130, 390, 347) y el aviso 10 y 3 días antes.

303 y 130 salen de core.datos.plazo: el día 20 del mes siguiente al trimestre, el 4T
el 30 de enero, y si ese día es sábado o domingo, el lunes. El 390 se presenta
con el 4T. El 347 vence el último día de febrero del año siguiente (AEAT lo
publica como «durante el mes de febrero»); sábado o domingo pasa al lunes, la
misma regla que plazo. No se mueven los festivos nacionales: plazo tampoco.
"""
from __future__ import annotations

import logging
import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger("plazos")
UMBRALES = (10, 3)
_ORDEN = {"303": 0, "130": 1, "390": 2, "347": 3}
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
          "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
LABEL = {
    "303": "Modelo 303 · IVA",
    "130": "Modelo 130 · IRPF",
    "390": "Modelo 390 · resumen anual de IVA",
    "347": "Modelo 347 · operaciones con terceros",
}


def hoy_madrid(hoy: date | datetime | None = None) -> date:
    if hoy is None:
        return datetime.now(ZoneInfo("Europe/Madrid")).date()
    if isinstance(hoy, datetime):
        return hoy.date()
    return hoy


def plazo_347(anio: int) -> date:
    """Último día del 347 de las operaciones de `anio`: fin de febrero del año siguiente."""
    y = int(anio) + 1
    d = date(y, 2, monthrange(y, 2)[1])
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def trimestre_actual(hoy: date) -> tuple[int, int]:
    return hoy.year, (hoy.month - 1) // 3 + 1


def trimestres_apartado(hoy: date) -> list[tuple[int, int, bool]]:
    """(año, trimestre, estimated) del trimestre en curso y, si su plazo sigue abierto, el anterior."""
    from core.datos import plazo
    y, q = trimestre_actual(hoy)
    py, pq = (y - 1, 4) if q == 1 else (y, q - 1)
    out: list[tuple[int, int, bool]] = []
    if plazo(py, pq) >= hoy:
        out.append((py, pq, False))
    out.append((y, q, True))
    return out


def _hitos(hoy: date, *, exento: bool, con_130: bool) -> list[dict]:
    """Modelos del plazo más cercano que todavía no ha pasado, ya filtrados para la cuenta."""
    from core.datos import filing_deadline
    y, q, d = filing_deadline(hoy)
    todos = []
    if not exento:
        todos.append({"date": d, "year": y, "q": q, "model": "303"})
        if q == 4:
            todos.append({"date": d, "year": y, "q": 4, "model": "390"})
    if con_130:
        todos.append({"date": d, "year": y, "q": q, "model": "130"})
    y347 = hoy.year - 1
    d347 = plazo_347(y347)
    if d347 < hoy:
        y347 = hoy.year
        d347 = plazo_347(y347)
    todos.append({"date": d347, "year": y347, "q": None, "model": "347"})
    if not todos:
        return []
    mejor = min(x["date"] for x in todos)
    return sorted((x for x in todos if x["date"] == mejor), key=lambda x: _ORDEN[x["model"]])


def _redondear(n) -> float:
    return round(float(n or 0), 2)


def _trozo(t, anio: int, q: int | None):
    if t is None or "anio" not in getattr(t, "columns", []):
        return t.iloc[0:0] if t is not None and hasattr(t, "iloc") else t
    sub = t[t.anio == anio]
    if q is not None and "trimestre" in sub.columns:
        sub = sub[sub.trimestre == q]
    return sub


def missing_de(t, anio: int, q: int | None) -> dict:
    """toReview: pendientes del periodo. noNif: gastos que ya cuentan y no traen NIF del proveedor."""
    from core.datos import approved, pending
    sub = _trozo(t, anio, q)
    if sub is None or not len(sub) or "tipo" not in sub.columns:
        return {"toReview": 0, "noNif": 0}
    rev = pending(sub[sub.tipo != "duplicada"])
    ok = approved(sub)
    gastos = ok[ok.tipo == "gasto"] if len(ok) else ok
    no = int(gastos.emisor_nif.map(lambda v: not str(v or "").strip()).sum()) if len(gastos) and "emisor_nif" in gastos.columns else 0
    return {"toReview": int(len(rev)), "noNif": no}


def cifras_modelo(cid: int, modelo: str, anio: int, q: int | None, t) -> float:
    """Importe del modelo. Reutiliza core.datos y api.anuales; no copia la fórmula."""
    from core.datos import approved, modelo_130, modelo_303
    if modelo == "303":
        return _redondear(modelo_303(approved(_trozo(t, anio, q))))
    if modelo == "130":
        m = modelo_130(t, anio, int(q or 0), cliente_id=cid)
        return 0.0 if not m else _redondear(m["to_pay"])
    if modelo == "390":
        from api.anuales import modelo_390
        return _redondear(modelo_390(t, anio)["result"])
    if modelo == "347":
        from api.anuales import modelo_347
        from core.datos import load_client
        nif = load_client(int(cid))[0][1]
        m = modelo_347(t, anio, nif)
        return _redondear(float(m["sales"]) + float(m["purchases"]))
    return 0.0


def quarter_item(cid: int, anio: int, q: int, estimated: bool, t=None, apartado: float = 0.0) -> dict:
    from api.facturas import _exento, _tabla
    from core.datos import aplica_130, plazo
    if t is None:
        t = _tabla(cid)
    m303 = 0.0 if _exento(cid) else cifras_modelo(cid, "303", anio, q, t)
    m130 = cifras_modelo(cid, "130", anio, q, t) if aplica_130(cid) else 0.0
    sub = _trozo(t, anio, q)
    invoices = int(sub.tipo.isin(["ingreso", "gasto", "revisar"]).sum()) if sub is not None and len(sub) and "tipo" in sub.columns else 0
    return {
        "year": int(anio), "q": int(q), "deadline": plazo(anio, q).isoformat(),
        "m303": m303, "m130": m130, "total": _redondear(max(m303, 0.0) + max(m130, 0.0)),
        "setAside": _redondear(apartado), "estimated": bool(estimated),
        "invoices": invoices, "toReview": missing_de(t, anio, q)["toReview"],
    }


def siguiente(cid: int, hoy: date, t=None) -> dict | None:
    """`next` de GET /taxes/deadlines, o None si a esta cuenta no le queda ningún modelo."""
    from api.facturas import _exento, _tabla
    from core.datos import aplica_130
    hitos = _hitos(hoy, exento=_exento(cid), con_130=aplica_130(cid))
    if not hitos:
        return None
    if t is None:
        t = _tabla(cid)
    models = []
    for h in hitos:
        anio_m, q_m = (h["year"], None) if h["model"] in ("390", "347") else (h["year"], h["q"])
        miss = missing_de(t, anio_m, q_m)
        models.append({
            "model": h["model"], "label": LABEL[h["model"]],
            "status": "missing" if miss["toReview"] or miss["noNif"] else "ready",
            "amount": cifras_modelo(cid, h["model"], h["year"], h["q"], t),
            "missing": miss,
        })
    con_q = [h for h in hitos if h["q"] is not None]
    base = con_q[0] if con_q else hitos[0]
    return {"date": hitos[0]["date"].isoformat(), "year": int(base["year"]), "q": base["q"],
            "daysLeft": (hitos[0]["date"] - hoy).days, "models": models}


def _fecha_larga(d: date) -> str:
    return f"{d.day} de {_MESES[d.month - 1]} de {d.year}"


def _eur(n: float) -> str:
    s = f"{abs(float(n)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{s} €"


def _aviso_texto(modelo: str, anio: int, q: int | None, limite: date, dias: int, amount: float, miss: dict) -> tuple[str, str]:
    titulo = f"Faltan {dias} días para presentar el modelo {modelo}"
    if modelo == "390":
        periodo = f"El resumen anual de IVA de {anio}"
    elif modelo == "347":
        periodo = f"Las operaciones con terceros de {anio}"
    else:
        periodo = f"El {q}T {anio}"
    if modelo == "347":
        cifra = (f"Hay operaciones declarables por {_eur(amount)}." if amount > 0.004
                 else "Con las facturas de ahora no llegas al mínimo de 3.005,06 € por tercero.")
    elif amount < -0.004:
        cifra = f"Te sale a compensar {_eur(amount)}."
    elif amount > 0.004:
        cifra = f"Te sale a ingresar {_eur(amount)}."
    else:
        cifra = "El resultado es 0,00 €."
    faltas = []
    if miss["toReview"]:
        n = miss["toReview"]
        faltas.append(f"{n} {'factura' if n == 1 else 'facturas'} por revisar")
    if miss["noNif"]:
        n = miss["noNif"]
        faltas.append(f"{n} {'gasto' if n == 1 else 'gastos'} sin NIF del proveedor")
    extra = (" Falta: " + " y ".join(faltas) + ".") if faltas else ""
    return titulo, f"{periodo} se presenta hasta el {_fecha_larga(limite)}. {cifra}{extra}"


def _que_avisar(hoy: date) -> list[tuple]:
    """(fecha, días, año, trimestre|None, modelo) que caen justo a 10 o 3 días, sin filtrar la cuenta."""
    from core.datos import plazo
    y0 = hoy.year
    out = []
    for anio, q in ((y0 - 1, 4), (y0, 1), (y0, 2), (y0, 3), (y0, 4), (y0 + 1, 1)):
        d = plazo(anio, q)
        left = (d - hoy).days
        if left not in UMBRALES:
            continue
        out.append((d, left, anio, q, "303"))
        out.append((d, left, anio, q, "130"))
        if q == 4:
            out.append((d, left, anio, q, "390"))
    for anio in (y0 - 1, y0):
        d = plazo_347(anio)
        left = (d - hoy).days
        if left in UMBRALES:
            out.append((d, left, anio, None, "347"))
    return out


def _mandar(c, cid: int, limite: date, dias: int, anio: int, q: int | None, modelo: str, t) -> None:
    """Aviso en la app y, si el correo está activo, el email. No hace commit."""
    from core.avisos import APP_URL, correo_activo, crear
    anio_m, q_m = (anio, None) if modelo in ("390", "347") else (anio, q)
    miss = missing_de(t, anio_m, q_m)
    amount = cifras_modelo(cid, modelo, anio, q, t)
    titulo, texto = _aviso_texto(modelo, anio, q, limite, dias, amount, miss)
    crear(c, cid, "plazo", titulo, texto, "/impuestos")
    if not correo_activo(c, cid):
        return
    u = c.execute("SELECT email FROM usuarios WHERE cliente_id=? LIMIT 1", (int(cid),)).fetchone()
    if not u or not u[0]:
        return
    cuerpo = (f"Hola:\n\n{titulo}.\n\n{texto}\n\n"
              f"Puedes verlo aquí: {APP_URL}/impuestos\n\n"
              f"Puedes desactivar estos correos en Ajustes › Preferencias: {APP_URL}/ajustes#preferencias\n\n"
              f"Cuadrano")
    from core import mailer
    try:
        if not mailer.enviar(u[0], titulo, cuerpo):
            log.warning("aviso de plazo no enviado (cliente %s)", cid)
    except Exception as e:  # noqa: BLE001  (el correo no puede tumbar la hora)
        log.warning("aviso de plazo no enviado (cliente %s): %s", cid, type(e).__name__)


def avisar_plazos(c, hoy: date | None = None) -> int:
    """Tras la sincronización de cada hora. Una vez por cuenta, modelo, periodo y umbral (10 o 3).

    Un fallo de una cuenta se registra y sigue con la siguiente. Devuelve cuántos avisos ha dejado.
    """
    dia = hoy_madrid(hoy)
    pendientes = _que_avisar(dia)
    if not pendientes:
        return 0
    from core.alertas import tabla as tabla_alertas
    from core.google_oauth import es_pro
    from core.pipeline import es_demo
    tabla_alertas(c)
    ids = [int(r[0]) for r in c.execute("SELECT id FROM clientes").fetchall()]
    n = 0
    for cid in ids:
        try:
            if es_demo(c, cid) or not es_pro(c, cid):
                continue
            from api.facturas import _exento
            from core.datos import aplica_130
            ex, con_130 = _exento(cid), aplica_130(cid)
            propios = [p for p in pendientes if not ((p[4] in ("303", "390") and ex) or (p[4] == "130" and not con_130))]
            if not propios:
                continue
            t = None
            for limite, left, anio, q, modelo in propios:
                tipo = f"plazo:{modelo}:{anio}:{'A' if q is None else q}:{left}"
                clave = limite.isoformat()
                if c.execute("SELECT 1 FROM alertas WHERE cliente_id=? AND dia=? AND tipo=?", (cid, clave, tipo)).fetchone():
                    continue
                if t is None:
                    from core.datos import load_client
                    t = load_client(cid)[1]
                _mandar(c, cid, limite, left, anio, q, modelo, t)
                c.execute("INSERT INTO alertas (cliente_id, dia, tipo, ts) VALUES (?,?,?,?)", (cid, clave, tipo, time.time()))
                c.commit()
                n += 1
        except Exception as e:  # noqa: BLE001
            log.warning("aviso de plazo cliente %s: %s", cid, type(e).__name__)
            try:
                c.rollback()
            except Exception:  # noqa: BLE001
                pass
    return n
