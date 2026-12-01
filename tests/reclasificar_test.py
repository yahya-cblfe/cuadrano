"""Reclasifica copias de los PDFs reales en BD temporal y compara con facturas.db y audit.csv. No escribe en la BD real."""
import csv, glob, io, shutil, sqlite3, tempfile, types
from collections import Counter
from pathlib import Path
import sys as _sys; from pathlib import Path as _P; _sys.path.insert(0, str(_P(__file__).resolve().parents[1]))   # raíz del proyecto
import core.pipeline as pipeline
TMP = Path(tempfile.mkdtemp(prefix="recl_"))
db = TMP / "t.db"
s = sqlite3.connect("file:facturas.db?mode=ro", uri=True); d = sqlite3.connect(db); s.backup(d)
real = [dict(zip([c[0] for c in s.execute("select rowid,* from facturas").description], r)) for r in s.execute("select rowid,* from facturas")]
s.close()
d.execute("DELETE FROM facturas"); d.commit()
_P = pipeline.Path; pipeline.Path = lambda p: TMP / p if str(p).startswith("datos") else _P(p)
pipeline.shutil = types.SimpleNamespace(copy2=lambda *a, **k: None)
raw = open("audit.csv", "rb").read()
try: txt = raw.decode("utf-8-sig")
except UnicodeDecodeError: txt = raw.decode("cp1252").lstrip("\ufeff").lstrip("ï»¿")
audit = {int(r["id"]): r for r in csv.DictReader(io.StringIO(txt))}
src = TMP / "src"; src.mkdir()
out, split_old, split_new = [], Counter(), Counter()
for r in real:
    a = r["archivo"]
    cand = glob.glob(f"datos/archivo/{r['cliente_id']}/*/*/*/{glob.escape(a)}") + glob.glob(f"datos/sync/{r['cliente_id']}/{glob.escape(a)}")
    split_old[r["tipo"]] += 1
    if not cand: out.append([r["rowid"], a, r["tipo"], "SIN ARCHIVO", "", "", ""]); split_new["?"] += 1; continue
    p = src / a; shutil.copy2(cand[0], p)      # copia real (shutil del script, no el parcheado)
    try: res = pipeline.procesar(p, d, r["cliente_id"])
    except Exception as e: res = f"ERROR {e}"
    n = d.execute("select tipo,base,iva,irpf,total,emisor_nif,receptor_nif,motivo from facturas where archivo=?", (a,)).fetchone()
    nt = n[0] if n else str(res); split_new[nt] += 1
    dif = []
    if nt != r["tipo"]: dif.append(f"tipo {r['tipo']}->{nt}")
    if n:
        for k, v in zip(("base", "iva", "total"), n[1:5:1][:2] + (n[4],)):
            if abs((v or 0) - (r[k] or 0)) > 0.02: dif.append(f"{k} {r[k]}->{v}")
        if (n[5], n[6]) != (r["emisor_nif"], r["receptor_nif"]): dif.append(f"nifs {r['emisor_nif']}/{r['receptor_nif']}->{n[5]}/{n[6]}")
    au = audit.get(r["rowid"], {})
    ok_audit = (nt == au.get("tipo_correcto")) if au else None
    out.append([r["rowid"], a, r["tipo"], nt, au.get("tipo_correcto", ""), ok_audit, "; ".join(dif), au.get("campos_mal", ""), (n[7] if n else "")])
    print(r["rowid"], a, r["tipo"], "->", nt, "| audit:", au.get("tipo_correcto"), "|", "; ".join(dif), flush=True)
with open("reclasificacion.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["id", "archivo", "tipo_db", "tipo_nuevo", "tipo_audit", "coincide_audit", "diferencias_vs_db", "campos_mal_audit", "motivo_nuevo"]); w.writerows(out)
print("\nsplit DB:", dict(split_old), " split nuevo:", dict(split_new))
print("tipo == audit:", sum(1 for o in out if o[5] is True), "/", sum(1 for o in out if o[5] is not None))
print("cambios tipo vs DB:", [(o[0], o[1], o[2], o[3]) for o in out if o[2] != o[3]])
d.close(); shutil.rmtree(TMP, ignore_errors=True)

