"""Rellena el texto para buscar (factura_textos) de las facturas que aún no lo tienen: las de antes de guardarlo y las fotos.
Por defecto solo sin IA (capa de texto de PDF y hojas: gratis) y simulando; las fotos y PDF escaneados necesitan --con-ia
(una llamada a la IA por documento, unos 0,002 € cada una, contando en el presupuesto de IA de la cuenta).

  python tools/rellenar_textos.py --cliente-id 1                 # simulación: cuántas hay y de qué tipo
  python tools/rellenar_textos.py --cliente-id 1 --aplicar       # PDF y hojas
  python tools/rellenar_textos.py --todos --aplicar --con-ia 50  # todas las cuentas; hasta 50 fotos por cuenta

Usa la BD y el almacenamiento configurados (DATABASE_URL / FACTURAS_DB, STORAGE). La sincronización de cada hora ya rellena
unas cuantas por pasada; esto es para hacerlo de una vez."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--cliente-id", type=int); g.add_argument("--todos", action="store_true")
    ap.add_argument("--aplicar", action="store_true", help="guarda de verdad (sin esto, solo cuenta)")
    ap.add_argument("--con-ia", type=int, default=0, help="transcripciones con IA por cuenta (fotos, PDF escaneados)")
    a = ap.parse_args(argv)
    from core import textos
    from core.pipeline import db
    c = db()
    try:
        cids = [a.cliente_id] if a.cliente_id else [r[0] for r in c.execute("SELECT id FROM clientes ORDER BY id").fetchall()]
        for cid in cids:
            falta = c.execute("SELECT COUNT(*) FROM facturas f WHERE cliente_id=? AND NOT EXISTS (SELECT 1 FROM factura_textos x "
                              "WHERE x.cliente_id=f.cliente_id AND x.factura_rowid=f.rowid)", (cid,)).fetchone()[0]
            if not a.aplicar:
                print(f"cliente {cid}: {falta} facturas sin texto para buscar (simulación: no se ha cambiado nada)"); continue
            textos.huerfanos(c, cid)
            r = textos.rellenar(c, cid, max_texto=10**6, max_ia=a.con_ia)
            print(f"cliente {cid}: {r['texto']} con texto del fichero, {r['ia']} transcritas con IA, {r['sin_fichero']} sin fichero, "
                  f"{r['pendientes']} pendientes (fotos: --con-ia)")
    finally:
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
