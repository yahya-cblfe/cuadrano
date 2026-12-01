"""Copia facturas.db (SQLite) a Postgres. Uso:
    set DATABASE_URL=postgresql://...   (o export en bash)
    python scripts/migrate_sqlite_to_pg.py [ruta_sqlite]
Crea el esquema con init_db/auth.init_db y copia las tablas clientes, usuarios, facturas, telegram_chats
(solo columnas comunes). Idempotente: ON CONFLICT DO NOTHING. Ajusta las secuencias de id al final."""
import sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config
config.load_env()
from core import db, auth, billing

TABLAS = ("clientes", "usuarios", "facturas", "telegram_chats", "google_tokens", "subscriptions")


def main(src_path=config.DB_PATH):
    if not db.is_pg(): sys.exit("Define DATABASE_URL (Postgres) antes de migrar")
    src = sqlite3.connect(f"file:{Path(src_path).resolve().as_posix()}?mode=ro", uri=True)
    dst = db.init_db(db.connect()); auth.init_db(); billing._con().close()
    for t in TABLAS:
        if not src.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone(): continue
        sc = [r[1] for r in src.execute(f"PRAGMA table_info({t})")]
        dc = {r[1] for r in dst.execute(f"PRAGMA table_info({t})")}
        cols = [c for c in sc if c in dc and c != "rowid"]
        sql = (f"INSERT INTO {t} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
               "ON CONFLICT DO NOTHING RETURNING 1")   # RETURNING evita el 'RETURNING id' automático
        n = 0
        for row in src.execute(f"SELECT {','.join(cols)} FROM {t}"):
            n += dst.execute(sql, row).fetchone() is not None
        print(f"{t}: {n} filas nuevas")
    for t in ("clientes", "usuarios"):
        dst.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'), COALESCE((SELECT MAX(id) FROM {t}),0)+1, false)")
    dst.commit(); dst.close(); src.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
