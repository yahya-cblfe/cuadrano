"""Puntúa procesar() contra datos/test/respuestas.csv usando una BD temporal (nunca la real)."""
from pathlib import Path
import argparse, csv, os, random, shutil, sqlite3, tempfile, time
_ap = argparse.ArgumentParser(); _ap.add_argument("--cliente-id", type=int, required=True)
_ap.add_argument("--dir", default="datos/test", help="carpeta con los documentos y respuestas.csv")
_ap.add_argument("--json", default=None, help="escribe aquí el resumen (aciertos, errores silenciosos, a revisar, tiempo)")
ARGS = _ap.parse_args()
DIR = Path(ARGS.dir)
from collections import Counter
import sys as _sys; from pathlib import Path as _P; _sys.path.insert(0, str(_P(__file__).resolve().parents[1]))   # raíz del proyecto
import core.pipeline as pipeline
from core.motor import limpia

TMP = Path(tempfile.mkdtemp(prefix="score_"))
db = TMP / "test.db"
os.environ["FACTURAS_DB"] = str(db)   # todo lo que abra core.pipeline.db() (plan, límites de IA y de facturas) va a la copia, nunca a facturas.db
s = sqlite3.connect("file:facturas.db?mode=ro", uri=True); d = sqlite3.connect(db); s.backup(d); s.close()
d.execute("DELETE FROM facturas"); d.execute("DELETE FROM usuarios") if d.execute("select 1 from sqlite_master where name='usuarios'").fetchone() else None
d.execute("DELETE FROM clientes WHERE id<>?", (ARGS.cliente_id,))
if d.execute("select 1 from sqlite_master where name='reglas_proveedor'").fetchone(): d.execute("DELETE FROM reglas_proveedor")
if d.execute("select 1 from sqlite_master where name='usuarios'").fetchone():   # la cuenta de pruebas es Pro: sus límites (facturas, IA) como los de un usuario Pro
    d.execute("INSERT INTO usuarios (email, cliente_id, plan, created_at) VALUES ('banco@example.invalid', ?, 'pro', '2026-01-01')", (ARGS.cliente_id,))
d.commit()
cid, nombre, nif, negocio = d.execute("select id,nombre,nif,negocio from clientes where id=?", (ARGS.cliente_id,)).fetchone()
_real_path = pipeline.Path
pipeline.Path = lambda p: TMP / p if str(p).startswith("datos") else _real_path(p)   # archivo -> temp
import types; pipeline.shutil = types.SimpleNamespace(copy2=lambda *a, **k: None)

esp = {r["archivo"]: r for r in csv.DictReader(open(DIR / "respuestas.csv", encoding="utf-8"))}
names = list(esp); random.seed(7); random.shuffle(names)
names.sort(key=lambda n: esp[n]["tipo_esperado"] == "repetida")   # copias exactas al final: el original va antes
blind = TMP / "blind"; blind.mkdir()
mapa = {}
for i, n in enumerate(names, 1):
    b = f"doc_{i:02d}{Path(n).suffix}"; shutil.copy2(DIR / n, blind / b); mapa[b] = n
with open(DIR / "mapa_ciego.csv", "w", newline="", encoding="utf-8") as f:
    csv.writer(f).writerows([["ciego", "archivo"]] + sorted(mapa.items()))

CAMPOS = ["tipo", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"]
def amt(x):
    try: return float(x)
    except (TypeError, ValueError): return 0.0
out, ok_campo, conf, revisiones = [], Counter(), Counter(), []
autos = silenciosos = revisar_n = archivadas = 0
import config
MODO_VOTO = config.voto_ia_no_factura()   # voto de la IA sobre qué es el documento (env VOTO_IA_NO_FACTURA)
votos, voto_tot = [], Counter()   # un registro por documento; totales de la decisión combinada (en 'log', la que se habría tomado)
pipeline.VOTOS = [] if MODO_VOTO != "off" else None
t0 = time.time()
for b in sorted(mapa):
    orig = mapa[b]; e = esp[orig]
    if pipeline.VOTOS is not None: pipeline.VOTOS.clear()
    try: res = pipeline.procesar(blind / b, d, cid, nif, negocio or "", nombre)
    except Exception as ex: res = f"ERROR {ex}"
    row = d.execute("select tipo,numero,fecha,emisor_nif,receptor_nif,base,iva,irpf,total,motivo,confianza,cuadra from facturas where archivo=?", (b,)).fetchone()
    g = dict(zip(CAMPOS + ["motivo", "confianza", "cuadra"], row)) if row else {"tipo": str(res)}
    fallos = []
    nofac = "nofac" in orig or orig.startswith("trampa_")   # documentos que no son facturas
    for k in CAMPOS:
        if e["tipo_esperado"] in ("revisar", "repetida") and k != "tipo": ok = True       # trampas: solo cuenta el tipo
        elif k == "tipo": ok = (g.get("tipo") == e["tipo_esperado"]) or (g.get("tipo") == "no_factura" and e["tipo_esperado"] == "revisar" and nofac)
        elif k in ("base", "iva", "irpf", "total"): ok = abs(amt(g.get(k)) - amt(e[k])) <= 0.02
        elif k in ("emisor_nif", "receptor_nif"): ok = limpia(g.get(k)) == limpia(e[k])
        elif k == "numero": ok = pipeline._num_norm(g.get(k)) == pipeline._num_norm(e[k])   # 'B / 35' = 'B/35', como al buscar duplicados
        else: ok = str(g.get(k) or "").strip().upper() == e[k].strip().upper()
        ok_campo[k] += ok
        if not ok: fallos.append(f"{k}: esperado={e['tipo_esperado'] if k == 'tipo' else e[k]} obtenido={g.get(k)}")
    conf[(e["tipo_esperado"], g.get("tipo"))] += 1
    c_ = float(g.get("confianza") or 0); c_ = c_ / 100 if c_ > 1 else c_
    auto = g.get("tipo") in ("ingreso", "gasto") and bool(g.get("cuadra")) and c_ >= 0.85   # la app la aprobaría sola
    silencioso = (auto and (bool(fallos) or e["tipo_esperado"] in ("revisar", "repetida"))) or (g.get("tipo") == "no_factura" and not nofac)  # aprobada sola y mal, o factura archivada como no-factura
    a_revisar = g.get("tipo") == "revisar" or (g.get("tipo") in ("ingreso", "gasto") and not auto)
    autos += auto; silenciosos += silencioso; revisar_n += a_revisar; archivadas += g.get("tipo") == "no_factura"
    if a_revisar: revisiones.append({"archivo": orig, "esperado": e["tipo_esperado"], "tipo": g.get("tipo"), "confianza": g.get("confianza"),
                                     "cuadra": g.get("cuadra"), "motivo": g.get("motivo", "")})
    if MODO_VOTO != "off":
        v = next((x for x in pipeline.VOTOS or [] if x["archivo"] == b), None)
        t2 = g.get("tipo")   # tipo con la decisión combinada: en 'log' se deduce de la que se habría tomado
        if v and v["cambia"] and MODO_VOTO == "log": t2 = "no_factura" if v["combinada"] == "archivar" else "revisar"
        cambia = t2 != g.get("tipo") or bool(v and v["cambia"])
        sil2 = (t2 == "no_factura" and not nofac) if cambia else silencioso
        rev2 = (t2 == "revisar") if cambia else a_revisar
        ia_nofac = bool(v and v["voto"]) and v["voto"] not in ("factura", "factura_simplificada")
        reglas_nofac = bool(v) and v["reglas"] != "nada"
        voto_tot.update({"docs": 1, "con_voto": bool(v and v["voto"]), "sin_voto": not (v and v["voto"]),
                         "acuerdo": bool(v and v["voto"]) and ia_nofac == reglas_nofac, "desacuerdo": bool(v and v["voto"]) and ia_nofac != reglas_nofac,
                         "ia_nofac_en_factura": ia_nofac and not nofac, "ia_nofac_segura_en_factura": ia_nofac and not nofac and v["conf"] >= 0.9,
                         "ia_factura_en_nofac": bool(v and v["voto"]) and not ia_nofac and nofac,
                         "cambios": cambia, "silenciosos": sil2, "revisar": rev2, "archivadas": t2 == "no_factura"})
        if v and v["voto"]: voto_tot["tipo:" + v["voto"]] += 1
        votos.append({"archivo": orig, "esperado": e["tipo_esperado"], "nofac": nofac, "tipo": g.get("tipo"), "tipo_combinada": t2,
                      "reglas": v["reglas"] if v else None, "ia": v["voto"] if v else None, "conf": v["conf"] if v else None,
                      "doc_type": v["doc_type"] if v else None, "doc_conf": v["doc_conf"] if v else None,
                      "acuerdo": None if not (v and v["voto"]) else ia_nofac == reglas_nofac, "cambia": cambia,
                      "silencioso": sil2, "senales": v["senales"] if v else None, "motivo": v["motivo"] if v else None})
        if cambia: print(f"   ~~ VOTO IA cambiaría: {orig} ({e['tipo_esperado']}) {g.get('tipo')} -> {t2} | IA {v and v['voto']} {v and v['conf']}"
                         f" | {v and v['motivo']}", flush=True)
    if silencioso: print("   !! ERROR SILENCIOSO:", orig, "|", " | ".join(fallos) or "no es factura y se aprobó", flush=True)
    out.append([orig, b, res, not fallos, " | ".join(fallos), g.get("motivo", ""), g.get("confianza", "")] +
               [g.get(k, "") for k in CAMPOS])
    print(b, orig, "->", res, "OK" if not fallos else "FAIL " + " | ".join(fallos), flush=True)
with open(DIR / "resultado.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "ciego", "resultado_procesar", "correcto", "fallos", "motivo", "confianza"] + [f"obt_{k}" for k in CAMPOS]); w.writerows(out)
n = len(out)
print(f"\nSCORE {sum(r[3] for r in out)}/{n}   ({time.time() - t0:.0f}s)")
print("per field:", {k: f"{ok_campo[k]}/{n}" for k in CAMPOS})
print("confusion (esperado, obtenido):", dict(conf))
print(f"AUTO {autos}/{n} aprobadas solas · SILENT {silenciosos} errores silenciosos · REVIEW {revisar_n} a revisar · ARCHIVADAS {archivadas} no-facturas")
if MODO_VOTO != "off":
    print(f"VOTO IA ({MODO_VOTO}): {voto_tot['con_voto']} con voto · {voto_tot['sin_voto']} sin voto · acuerdo {voto_tot['acuerdo']} · "
          f"desacuerdo {voto_tot['desacuerdo']} · IA dice no-factura en factura real {voto_tot['ia_nofac_en_factura']} "
          f"(segura {voto_tot['ia_nofac_segura_en_factura']}) · IA dice factura en no-factura {voto_tot['ia_factura_en_nofac']} · "
          f"cambia {voto_tot['cambios']} -> SILENT {voto_tot['silenciosos']} · REVIEW {voto_tot['revisar']} · ARCHIVADAS {voto_tot['archivadas']}")
    for x in votos:
        if x["acuerdo"] is False: print(f"   desacuerdo: {x['archivo']} ({x['esperado']}) reglas={x['reglas']} IA={x['ia']} {x['conf']}")
if ARGS.json:
    import json
    Path(ARGS.json).write_text(json.dumps({"dir": str(DIR), "n": n, "correctos": sum(r[3] for r in out), "auto": autos, "silenciosos": silenciosos,
        "revisar": revisar_n, "archivadas": archivadas, "segundos": round(time.time() - t0), "campos": {k: ok_campo[k] for k in CAMPOS},
        "fallos": [r[0] + ": " + r[4] for r in out if not r[3]], "revisiones": revisiones,
        "voto": {"modo": MODO_VOTO, **voto_tot, "cambios_lista": [x for x in votos if x["cambia"]],
                 "desacuerdos": [x for x in votos if x["acuerdo"] is False], "docs_lista": votos} if MODO_VOTO != "off" else None},
        ensure_ascii=False, indent=1), encoding="utf-8")
d.close(); shutil.rmtree(TMP, ignore_errors=True)

