"""Modelos anuales (plan Pro, prueba incluida): 390 (resumen anual de IVA) y 347 (operaciones con terceros).

GET /v1/taxes/annual/390?year=2026[&format=csv]  -> casillas del año y los 303 de cada trimestre.
GET /v1/taxes/annual/347?year=2026[&format=csv]  -> terceros por NIF con más de 3.005,06 € (IVA incluido) en el año.
Gratis: 403 plan_required. Mismas facturas que cuentan para el 303/130 (core.datos.approved)."""
from __future__ import annotations

import pandas as pd
from starlette.responses import Response

from api.base import ApiError, ruta

UMBRAL_347 = 3005.06
PRO_MSG = "Los modelos 390 y 347 son del plan Pro."


def _anio(request) -> int:
    from api.facturas import hoy
    y = request.query_params.get("year")
    if y is None: return hoy().year - (1 if hoy().month == 1 else 0)   # en enero se presenta el del año anterior
    try: y = int(y)
    except (TypeError, ValueError): raise ApiError(400, "invalid_period", "Indica el año.") from None
    if not 2000 <= y <= 2100: raise ApiError(400, "invalid_period", "Indica el año.")
    return y


def _exigir_pro(cid: int) -> None:
    from core import uso
    from core.google_oauth import es_pro
    from core.pipeline import db
    c = db()
    try:
        uso.empezar_prueba_si_toca(c, cid)
        if not es_pro(c, cid): raise ApiError(403, "plan_required", PRO_MSG)
    finally: c.close()


def _csv(df: pd.DataFrame, nombre: str) -> Response:
    from core.datos import csv_safe
    return Response(csv_safe(df), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{nombre}.csv"'})


# ---------- 390 ----------
def modelo_390(t: pd.DataFrame, y: int) -> dict:
    """Resumen anual de IVA a partir de la tabla de facturas: devengado y deducible por tipo, resultado y los 303 del año."""
    from core.datos import approved, vat_by_rate
    ok = approved(t[t.anio == y])
    by = vat_by_rate(ok)
    cajas = []
    for rt in sorted((r for r in by if r), reverse=False):
        cajas += [{"box": "", "label": f"IVA devengado: base imponible al {rt:g} %", "value": round(by[rt][0], 2)},
                  {"box": "", "label": f"IVA devengado: cuota al {rt:g} %", "value": round(by[rt][1], 2)}]
    dev = round(sum(v[1] for v in by.values()), 2)
    base_ded, ded = round(sum(v[2] for v in by.values()), 2), round(sum(v[3] for v in by.values()), 2)
    res = round(dev - ded, 2)
    cajas += [{"box": "", "label": "Total cuotas de IVA devengado", "value": dev},
              {"box": "", "label": "IVA deducible en operaciones interiores corrientes: base", "value": base_ded},
              {"box": "", "label": "IVA deducible en operaciones interiores corrientes: cuota", "value": ded},
              {"box": "", "label": "Resultado del régimen general (devengado − deducible)", "value": res}]
    trimestres = []
    for q in (1, 2, 3, 4):
        b = vat_by_rate(approved(t[(t.anio == y) & (t.trimestre == q)]))
        trimestres.append({"q": q, "result": round(sum(v[1] for v in b.values()) - sum(v[3] for v in b.values()), 2)})
    return {"model": "390", "year": y, "result": res, "boxes": cajas, "quarters": trimestres,
            "sum303": round(sum(x["result"] for x in trimestres), 2)}


# ---------- 347 ----------
def _nif(v) -> str:
    return "".join(ch for ch in str(v or "").upper() if ch.isalnum())


def modelo_347(t: pd.DataFrame, y: int, mi_nif: str | None = None) -> dict:
    """Terceros con más de 3.005,06 € (base + IVA) en el año, por NIF: ventas (clave B) y compras (clave A) por separado,
    con el desglose trimestral. No entran las facturas con retención de IRPF (van en el 190/111), ni las que no tienen el
    NIF del tercero (se cuentan aparte para revisarlas)."""
    from core.datos import approved
    ok = approved(t[t.anio == y]).copy()
    mio = _nif(mi_nif)
    filas, sin_nif, con_ret = {}, 0, 0
    for r in ok.itertuples():
        if float(getattr(r, "irpf", 0) or 0) > 0: con_ret += 1; continue
        venta = r.tipo == "ingreso"
        nif = _nif(r.receptor_nif if venta else r.emisor_nif)
        if not nif or nif == mio: sin_nif += 1; continue
        nombre = (getattr(r, "receptor_nombre", None) if venta else getattr(r, "emisor_nombre", None)) or ""
        clave = "B" if venta else "A"
        f = filas.setdefault((nif, clave), {"nif": nif, "name": "", "key": clave, "total": 0.0, "quarters": [0.0, 0.0, 0.0, 0.0]})
        if nombre and not f["name"]: f["name"] = str(nombre)
        imp = float(r.base or 0) + float(r.iva or 0)
        f["total"] += imp
        q = int(r.trimestre) if r.trimestre in (1, 2, 3, 4) else 1
        f["quarters"][q - 1] += imp
    out = []
    for f in filas.values():
        if abs(f["total"]) > UMBRAL_347:
            f["total"] = round(f["total"], 2); f["quarters"] = [round(x, 2) for x in f["quarters"]]; out.append(f)
    out.sort(key=lambda f: (f["key"] != "B", -f["total"]))
    return {"model": "347", "year": y, "threshold": UMBRAL_347, "parties": out,
            "sales": round(sum(f["total"] for f in out if f["key"] == "B"), 2),
            "purchases": round(sum(f["total"] for f in out if f["key"] == "A"), 2),
            "excludedWithholding": con_ret, "excludedNoNif": sin_nif}


def _datos(cid: int):
    from core.datos import load_client
    (_, nif), t = load_client(cid)
    return t, nif


@ruta()
def m390(request, u, _b):
    cid = u["cliente_id"]; _exigir_pro(cid); y = _anio(request)
    from api.facturas import _exento
    if _exento(cid): raise ApiError(400, "vat_exempt", "Tu negocio está exento de IVA: no presentas el modelo 390.")
    t, _ = _datos(cid)
    m = modelo_390(t, y)
    if request.query_params.get("format") == "csv":
        filas = [{"concepto": b["label"], "importe": b["value"]} for b in m["boxes"]]
        filas += [{"concepto": f"Resultado del 303 del {x['q']}T", "importe": x["result"]} for x in m["quarters"]]
        filas += [{"concepto": "Suma de los 303 del año", "importe": m["sum303"]}]
        return _csv(pd.DataFrame(filas), f"cuadrano_390_{y}")
    return m


@ruta()
def m347(request, u, _b):
    cid = u["cliente_id"]; _exigir_pro(cid); y = _anio(request)
    t, nif = _datos(cid)
    m = modelo_347(t, y, nif)
    if request.query_params.get("format") == "csv":
        filas = [{"nif": f["nif"], "nombre": f["name"], "clave": f["key"], "total_anual": f["total"],
                  "1T": f["quarters"][0], "2T": f["quarters"][1], "3T": f["quarters"][2], "4T": f["quarters"][3]} for f in m["parties"]]
        df = pd.DataFrame(filas, columns=["nif", "nombre", "clave", "total_anual", "1T", "2T", "3T", "4T"])
        return _csv(df, f"cuadrano_347_{y}")
    return m
