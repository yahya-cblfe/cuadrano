"""Test bench: generates hard documents with several seeds and runs them through the AI (local Ollama or Gemini) on a
temporary database, to measure accuracy and above all SILENT ERRORS (approved automatically but wrong).

  python tools/banco.py --cliente-id 3 --provider local --texto qwen2.5:14b --imagen qwen2.5vl:7b --semillas 1,2 --real
  python tools/banco.py --cliente-id 3 --provider vertex --semillas 20261016 --real

Each seed = ~50 new documents (gen_test_hard.py); --real adds the 9 hand-made real-world cases (datos/test_real).
Results: datos/banco/<label>.json and one line per set. Never touches facturas.db (score_test works on a copy)."""
import argparse, json, os, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def _env(a, db: Path) -> dict:
    e = {**os.environ, "PYTHONIOENCODING": "utf-8", "FACTURAS_TESTING": "1", "FACTURAS_DB": str(db), "LLM_PROVIDER": a.provider,
         "VOTO_IA_NO_FACTURA": a.voto}
    if a.provider == "local":
        e["OLLAMA_MODEL_TEXT"], e["OLLAMA_MODEL_IMAGE"] = a.texto, a.imagen or a.texto
    else:
        e.setdefault("GCP_PROJECT", "your-gcp-project"); e.setdefault("GCP_LOCATION", "eu")
    return e


def _bd_limites(db: Path) -> None:
    """AI-limits database for the run: the test client on the top plan, call counters empty (a bench run is not abuse)."""
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE IF NOT EXISTS usuarios (cliente_id INTEGER, plan TEXT)")
    c.execute("DELETE FROM usuarios"); c.execute("INSERT INTO usuarios VALUES (?, 'premium')", (a.cliente_id,))
    c.execute("CREATE TABLE IF NOT EXISTS ia_uso (cliente_id INTEGER NOT NULL, mes TEXT NOT NULL, llamadas INTEGER NOT NULL DEFAULT 0, "
              "tok_in INTEGER NOT NULL DEFAULT 0, tok_out INTEGER NOT NULL DEFAULT 0, coste REAL NOT NULL DEFAULT 0, PRIMARY KEY (cliente_id, mes))")
    for t in ("ia_llamadas",):
        c.execute(f"DROP TABLE IF EXISTS {t}")
    c.commit(); c.close()


def _coste(db: Path) -> tuple[int, float, int, int]:
    """(AI calls, € spent, tokens in, tokens out) recorded by core.ia_limites during the run (0 with the local model)."""
    try:
        c = sqlite3.connect(db)
        r = c.execute("SELECT COALESCE(SUM(llamadas),0), COALESCE(SUM(coste),0), COALESCE(SUM(tok_in),0), COALESCE(SUM(tok_out),0) FROM ia_uso").fetchone()
        c.close()
        return int(r[0]), round(float(r[1]), 4), int(r[2]), int(r[3])
    except sqlite3.Error:
        return 0, 0.0, 0, 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cliente-id", type=int, required=True)
    ap.add_argument("--provider", choices=["local", "vertex"], default="local")
    ap.add_argument("--texto", default="qwen2.5:14b", help="modelo de Ollama para texto")
    ap.add_argument("--imagen", default=None, help="modelo de Ollama para imágenes (por defecto, el de texto)")
    ap.add_argument("--semillas", default="20261016", help="semillas separadas por comas; cada una genera ~50 documentos")
    ap.add_argument("--real", action="store_true", help="incluye los 9 casos reales de datos/test_real")
    ap.add_argument("--extremos", action="store_true", help="solo datos/banco/extremos (tools/extremos.py): barato para Gemini")
    ap.add_argument("--dirs", default=None, help="carpetas propias con respuestas.csv (separadas por comas, se admiten rutas absolutas): "
                    "sustituyen a los conjuntos; p. ej. facturas reales que no deben entrar en el repositorio")
    ap.add_argument("--out", default=None, help="carpeta de resultados (por defecto datos/banco); con datos reales, fuera del repositorio")
    ap.add_argument("--etiqueta", default=None)
    ap.add_argument("--voto", choices=["off", "log", "on"], default="log",
                    help="voto de la IA sobre qué es el documento (VOTO_IA_NO_FACTURA): 'log' lo anota sin cambiar nada")
    a = ap.parse_args()
    etiqueta = a.etiqueta or (f"{a.texto}+{a.imagen or a.texto}" if a.provider == "local" else "gemini").replace(":", "_").replace("/", "_")
    out = Path(a.out) if a.out else ROOT / "datos" / "banco"; out.mkdir(parents=True, exist_ok=True)
    db = Path(tempfile.gettempdir()) / f"banco_{os.getpid()}.db"
    conjuntos = (["datos/test_real"] if a.real else []) + [f"datos/banco/hard_{s}" for s in a.semillas.split(",") if s.strip()]
    if a.extremos: conjuntos = ["datos/banco/extremos"]
    if a.dirs: conjuntos = [c.strip() for c in a.dirs.split(",") if c.strip()]
    for c in conjuntos:   # generate missing sets (same seed = same documents, so models are compared on identical inputs)
        if c.startswith("datos/banco/") and not (ROOT / c / "respuestas.csv").exists():
            subprocess.run([PY, "gen_test_hard.py", "--cliente-id", str(a.cliente_id), "--seed", c.rsplit("_", 1)[1], "--out", c],
                           cwd=ROOT, check=True, env=_env(a, db), capture_output=True)
    res, t0 = [], time.time()
    for c in conjuntos:
        _bd_limites(db)
        js = out / f"{etiqueta}__{Path(c).name}.json"
        p = subprocess.run([PY, "tests/score_test.py", "--cliente-id", str(a.cliente_id), "--dir", c, "--json", str(js)],
                           cwd=ROOT, env=_env(a, db), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if p.returncode or not js.exists():
            print(f"{c}: FALLO\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}", flush=True); continue
        r = json.loads(js.read_text(encoding="utf-8")); res.append(r)
        print(f"{etiqueta} · {Path(c).name:>14}: {r['correctos']}/{r['n']} correctas · {r['auto']} solas · "
              f"SILENCIOSOS {r['silenciosos']} · {r['revisar']} a revisar · {r['segundos']}s", flush=True)
        for f in r["fallos"]: print("     -", f[:220], flush=True)
        for x in (r.get("voto") or {}).get("cambios_lista", []):
            print(f"     ~ voto IA cambiaría {x['archivo']} ({x['esperado']}): {x['tipo']} -> {x['tipo_combinada']}"
                  f"{' ¡SILENCIOSO!' if x['silencioso'] else ''} | IA {x['ia']} {x['conf']} | {x['motivo']}", flush=True)
    n = sum(r["n"] for r in res)
    tot = {"etiqueta": etiqueta, "provider": a.provider, "texto": a.texto, "imagen": a.imagen or a.texto, "conjuntos": [r["dir"] for r in res],
           "n": n, "correctos": sum(r["correctos"] for r in res), "auto": sum(r["auto"] for r in res),
           "silenciosos": sum(r["silenciosos"] for r in res), "revisar": sum(r["revisar"] for r in res),
           "segundos": round(time.time() - t0), "seg_por_doc": round((time.time() - t0) / max(n, 1), 1)}
    tot["llamadas_ia"], tot["coste_eur"], tot["tok_in"], tot["tok_out"] = _coste(db)
    tot["por_doc"] = {"segundos": tot["seg_por_doc"], "llamadas": round(tot["llamadas_ia"] / max(n, 1), 2),
                      "eur": round(tot["coste_eur"] / max(n, 1), 6), "tok_in": round(tot["tok_in"] / max(n, 1)),
                      "tok_out": round(tot["tok_out"] / max(n, 1))}
    vs = [r["voto"] for r in res if r.get("voto")]
    if vs:   # voto de la IA: totales de todos los conjuntos y cada documento cuyo resultado cambiaría
        claves = sorted({k for v in vs for k, x in v.items() if isinstance(x, int) and not isinstance(x, bool)})
        tot["voto"] = {"modo": a.voto, **{k: sum(v.get(k, 0) for v in vs) for k in claves},
                       "cambios_lista": [x for v in vs for x in v["cambios_lista"]], "desacuerdos": [x for v in vs for x in v["desacuerdos"]]}
    (out / f"{etiqueta}.json").write_text(json.dumps(tot, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"TOTAL {etiqueta}: {tot['correctos']}/{n} correctas · {tot['auto']} aprobadas solas · SILENCIOSOS {tot['silenciosos']} · "
          f"{tot['revisar']} a revisar · {tot['seg_por_doc']} s/doc · {tot['llamadas_ia']} llamadas IA · {tot['coste_eur']} €", flush=True)
    d_ = tot["por_doc"]
    print(f"POR DOCUMENTO: {d_['segundos']} s · {d_['llamadas']} llamadas IA · {d_['eur'] * 1000:.2f} €/1000 docs · "
          f"{d_['tok_in']} tokens de entrada · {d_['tok_out']} de salida", flush=True)
    if "voto" in tot:
        v = tot["voto"]
        print(f"VOTO IA ({v['modo']}): {v.get('con_voto', 0)} con voto · {v.get('sin_voto', 0)} sin voto · acuerdo {v.get('acuerdo', 0)} · "
              f"desacuerdo {v.get('desacuerdo', 0)} · IA dice no-factura en factura real {v.get('ia_nofac_en_factura', 0)} "
              f"(segura {v.get('ia_nofac_segura_en_factura', 0)}) · IA dice factura en no-factura {v.get('ia_factura_en_nofac', 0)}", flush=True)
        print(f"  con la regla combinada: cambian {v.get('cambios', 0)} · SILENCIOSOS {v.get('silenciosos', 0)} · "
              f"{v.get('revisar', 0)} a revisar · {v.get('archivadas', 0)} archivadas", flush=True)
        print("  tipos IA:", {k[5:]: x for k, x in v.items() if k.startswith("tipo:")}, flush=True)
        for x in v["desacuerdos"]: print(f"  desacuerdo: {x['archivo']} ({x['esperado']}) reglas={x['reglas']} IA={x['ia']} {x['conf']}", flush=True)
    db.unlink(missing_ok=True)
