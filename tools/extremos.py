"""Builds datos/banco/extremos: a small, cheap set for Gemini runs (~60 documents, a few cents), with the hardest cases
plus some ordinary ones. Taken from the real-world set and the generated hard sets:
  - all 11 real-world cases (scans, tickets, QR, reverse charge, Excel, telecom bill, marketplace...);
  - all replicas of real company templates in datos/test_plantillas (gen_test_plantillas.py: no "emisor/receptor" labels);
  - every photo, multi-page invoice, credit note and English invoice of one hard set, plus 4 non-invoices;
  - every document any model got wrong in datos/banco/*.json (the failures the bench found);
  - 4 ordinary PDFs as a control.
Usage: python tools/extremos.py   (then: python tools/banco.py --cliente-id 3 --provider vertex --extremos)"""
import csv, json, re, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANCO = ROOT / "datos" / "banco"
OUT = BANCO / "extremos"


def filas(carpeta: Path) -> list[dict]:
    with open(carpeta / "respuestas.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    if OUT.exists(): shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    elegidos: dict[str, tuple[Path, dict]] = {}
    def tomar(carpeta: Path, r: dict, pref: str):
        if r["tipo_esperado"] == "repetida": return   # byte copies need their original next to them: not useful here
        elegidos.setdefault(f"{pref}{r['archivo']}", (carpeta / r["archivo"], r))
    real = ROOT / "datos" / "test_real"
    for r in filas(real): tomar(real, r, "real_")
    plant = ROOT / "datos" / "test_plantillas"
    if (plant / "respuestas.csv").exists():
        for r in filas(plant): tomar(plant, r, "tpl_")
    fallidos = set()
    for js in BANCO.glob("*__*.json"):   # failures found by any model in any bench run
        d = json.loads(js.read_text(encoding="utf-8"))
        fallidos |= {(Path(d["dir"]).name, f.split(":", 1)[0]) for f in d.get("fallos", [])}
    for carpeta in sorted(BANCO.glob("hard_*")):
        if not (carpeta / "respuestas.csv").exists(): continue
        rs, pref = filas(carpeta), carpeta.name.replace("hard_", "s") + "_"
        for r in rs:
            if (carpeta.name, r["archivo"]) in fallidos: tomar(carpeta, r, pref)
        if carpeta.name == "hard_7":   # one hard set in full detail: every risky type + a few controls
            for r in rs:
                if re.search(r"foto|multipage|rectificativa|_en\.", r["archivo"]): tomar(carpeta, r, pref)
            for r in [r for r in rs if r["tipo_esperado"] == "revisar"][:4] + [r for r in rs if re.search(r"_pdf\.pdf$", r["archivo"])][:4]:
                tomar(carpeta, r, pref)
    with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(next(iter(elegidos.values()))[1].keys()))
        w.writeheader()
        for nombre, (src, r) in sorted(elegidos.items()):
            shutil.copy2(src, OUT / nombre); w.writerow({**r, "archivo": nombre})
    print(f"{len(elegidos)} documentos en {OUT.relative_to(ROOT)} · fallos previos incluidos: {len(fallidos)}")
