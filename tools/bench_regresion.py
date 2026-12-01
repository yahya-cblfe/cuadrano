"""Banco de regresión con los fallos reales del escáner (y con reglas aprendidas, core.reglas). Los documentos y el
manifiesto viven en datos/banco/regresion/ (datos personales: nunca en git). Cada caso va en una cuenta nueva de una BD
temporal, por el mismo camino que una subida (pipeline.ingest_file), y se compara con lo esperado.

  python tools/bench_regresion.py                      # IA por defecto del entorno (local: Ollama)
  LLM_PROVIDER=vertex GCP_PROJECT=your-gcp-project GCP_LOCATION=eu python tools/bench_regresion.py   # como producción
  python tools/bench_regresion.py --solo "Factura 39"  # solo los casos cuyo nombre contiene eso

casos.json: {"titular": {"nif": "...", "nombre": "..."}, "casos": [{"nombre", "archivo", "origen"?, "regla"?: {"nif", "nombre",
"tipo"}, "espera": {"estado": "ok"|"descartado", "motivo"?, "tipo"?, "revisar"?: bool, "emisor_nif"?, "receptor_nif"?,
"total"?}}]}. Sale con código 1 si algún caso falla."""
import argparse, json, os, shutil, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANCO = ROOT / "datos" / "banco" / "regresion"
TMP = Path(tempfile.mkdtemp(prefix="bench_regresion_"))
os.environ.update(DATABASE_URL="", FACTURAS_DB=str(TMP / "b.db"), STORAGE="local", GOOGLE_SCAN="off")
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
config.DATOS_DIR = TMP / "datos"; config.SYNC_DIR = config.DATOS_DIR / "sync"   # nunca datos/ de verdad
from core import auth, reglas  # noqa: E402
from core.db import connect, init_db  # noqa: E402
import core.pipeline as P  # noqa: E402

CONF_MIN = 0.85


def cuenta(i: int, nif: str, nombre: str) -> int:
    """Cuenta nueva en una BD y un almacenamiento propios del caso (un NIF solo puede tener una cuenta)."""
    os.environ["FACTURAS_DB"] = str(TMP / f"b{i}.db"); init_db(connect(os.environ["FACTURAS_DB"])).close()
    config.DATOS_DIR = TMP / f"datos{i}"; config.SYNC_DIR = config.DATOS_DIR / "sync"
    uid = auth.register(f"bench{i}@cuadrano.test", "Bench-" + os.urandom(6).hex(), nif, db=os.environ["FACTURAS_DB"])
    c = connect(os.environ["FACTURAS_DB"])
    try:
        cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        c.execute("UPDATE clientes SET nombre=? WHERE id=?", (nombre, cid)); c.commit(); return cid
    finally: c.close()


def caso(i: int, k: dict, titular: dict) -> tuple[bool, str]:
    cid = cuenta(i, titular["nif"], titular["nombre"])
    if k.get("regla"):
        c = connect(os.environ["FACTURAS_DB"])
        try: reglas.guardar(c, cid, k["regla"].get("nif"), k["regla"].get("nombre"), k["regla"]["tipo"]); c.commit()
        finally: c.close()
    src = BANCO / k["archivo"]
    if not src.exists(): return False, "falta el archivo"
    tmp = TMP / f"{i}_{src.name}"; shutil.copy(src, tmp)
    r = P.ingest_file(cid, tmp, origen=k.get("origen", "drive"))
    e, got, fallos = k["espera"], {"estado": r.get("estado"), "motivo": r.get("motivo")}, []
    if r.get("factura_id"):
        c = connect(os.environ["FACTURAS_DB"])
        try: f = c.execute("SELECT tipo, emisor_nif, receptor_nif, total, confianza, cuadra FROM facturas WHERE rowid=?", (r["factura_id"],)).fetchone()
        finally: c.close()
        got.update(tipo=f[0], emisor_nif=f[1] or "", receptor_nif=f[2] or "", total=f[3], revisar=f[0] == "revisar" or not f[5] or float(f[4] or 0) < CONF_MIN)
    for campo, v in e.items():
        g = got.get(campo)
        ok = (abs(float(g or 0) - float(v)) < 0.01) if campo == "total" else (v.lower() in str(g or "").lower()) if campo == "motivo" else g == v
        if not ok: fallos.append(f"{campo}: esperado {v!r}, salió {g!r}")
    return not fallos, "; ".join(fallos) or f"{got.get('tipo') or got['estado']}{' (revisar)' if got.get('revisar') else ''}"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--solo", default="")
    a = ap.parse_args()
    man = json.loads((BANCO / "casos.json").read_text(encoding="utf-8"))
    print(f"IA: {config.llm_provider()}  ·  {BANCO}")
    bien = total = 0
    for i, k in enumerate(man["casos"]):
        if a.solo.lower() not in k["nombre"].lower(): continue
        t0 = time.time()
        try: ok, txt = caso(i, k, man["titular"])
        except Exception as e: ok, txt = False, f"{type(e).__name__}: {str(e)[:120]}"  # noqa: BLE001
        total += 1; bien += ok
        print(f"{'OK ' if ok else 'MAL'}  {k['nombre'][:52]:52}  {time.time() - t0:5.1f} s  {txt}", flush=True)
    print(f"{bien}/{total} bien")
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(0 if bien == total else 1)


if __name__ == "__main__":
    main()
