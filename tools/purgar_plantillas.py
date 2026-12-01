"""Quita las facturas que salieron de pestañas de plantilla sin rellenar (DD/MM/AAAA, «Nombre Cliente», «Producto 1»…) de
hojas de cálculo importadas antes de que el escaneo las saltara. Por defecto NO borra nada: lista lo que borraría y por qué.

  python tools/purgar_plantillas.py --cliente-id 1            # simulación: solo lista
  python tools/purgar_plantillas.py --cliente-id 1 --aplicar  # borra esas filas (como «Borrar» en la app)

Usa la BD de siempre (DATABASE_URL en producción, si no FACTURAS_DB / facturas.db) y el almacenamiento configurado (STORAGE).
Una fila se borra si su documento en sync/<cliente>/ es todo plantilla, o si su total solo aparece en páginas de plantilla y
en ninguna página real, o si sus datos (número, emisor) traen las marcas de plantilla. Al borrar, el documento queda descartado
por nombre y, si vino de Drive, por el id del fichero: no vuelve en el próximo escaneo."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # raíz del proyecto


def _importes(total) -> set[str]:
    """990.04 -> {'990,04', '990.04'}; 1234.5 -> {'1.234,50', '1234,50', '1,234.50', '1234.50'}."""
    t = abs(float(total or 0))
    en, plano = f"{t:,.2f}", f"{t:.2f}"
    return {en, plano, en.replace(",", "_").replace(".", ",").replace("_", "."), plano.replace(".", ",")}


def motivo(fila: dict, textos: list[str] | None) -> str | None:
    """Por qué la fila sale de una plantilla (o None). textos: texto de cada página del documento (None si no hay fichero)."""
    from core.formatos import con_marcas, hojas_reales
    if con_marcas(" ".join(str(fila.get(k) or "") for k in ("numero", "emisor_nombre", "receptor_nombre"))):
        return "número o emisor con marcas de plantilla"
    if not textos: return None
    reales = hojas_reales(textos)
    if not reales: return "todas las páginas son plantilla"
    if len(reales) < len(textos) and float(fila.get("total") or 0):
        imp = _importes(fila["total"])
        plantillas = [t for t in textos if t not in reales]
        if any(i in t for t in plantillas for i in imp) and not any(i in t for t in reales for i in imp):
            return "el total solo aparece en una pestaña de plantilla"
    return None


def textos_de(cid: int, archivo: str) -> list[str] | None:
    import pdfplumber
    from core import storage
    k = f"sync/{int(cid)}/{archivo}"
    if not str(archivo).lower().endswith(".pdf") or not storage.existe(k): return None
    try:
        with pdfplumber.open(storage.ruta_local(k)) as pdf: return [(p.extract_text() or "") for p in pdf.pages]
    except Exception:  # noqa: BLE001  (PDF ilegible: no se toca)
        return None
    finally: storage.soltar(k)


def candidatas(cid: int, con=None) -> list[dict]:
    from core.pipeline import db
    c = con or db()
    try:
        cols = ("rowid", "archivo", "origen", "fecha", "total", "numero", "emisor_nombre", "receptor_nombre")
        filas = [dict(zip(cols, r)) for r in c.execute(
            f"SELECT {', '.join(cols)} FROM facturas WHERE cliente_id=? AND tipo IN ('ingreso','gasto','revisar') ORDER BY rowid",
            (int(cid),)).fetchall()]
    finally:
        if con is None: c.close()
    out, cache = [], {}
    for f in filas:
        if f["archivo"] not in cache: cache[f["archivo"]] = textos_de(cid, f["archivo"])
        m = motivo(f, cache[f["archivo"]])
        if m: out.append({**f, "motivo": m})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cliente-id", type=int, required=True)
    ap.add_argument("--aplicar", action="store_true", help="borra de verdad (sin esto, solo lista)")
    a = ap.parse_args(argv)
    filas = candidatas(a.cliente_id)
    for f in filas:
        print(f"{f['rowid']:>7}  {str(f['fecha'] or '')[:10]:10}  {float(f['total'] or 0):>10.2f}  {f['origen'] or '':8}  {f['motivo']}  [{f['archivo']}]")
    print(f"\n{len(filas)} factura(s) de plantilla en el cliente {a.cliente_id}.")
    if not filas: return 0
    if not a.aplicar:
        print("Simulación: no se ha borrado nada. Repite con --aplicar para borrarlas."); return 0
    from api.facturas import _borrar
    n = _borrar(a.cliente_id, [f["rowid"] for f in filas])
    print(f"Borradas {n}; sus documentos quedan descartados y no volverán en el próximo escaneo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
