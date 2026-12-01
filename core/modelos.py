"""Helpers de modelos fiscales por tipo de cliente ('autonomo' | 'sociedad')."""
from core import db as _db


def tipo_cliente(cliente_id: int, db: str | None = None) -> str | None:
    """Tipo del cliente ('autonomo' | 'sociedad'), o None si no existe."""
    c = _db.connect(db)
    try:
        r = c.execute("SELECT tipo FROM clientes WHERE id=?", (cliente_id,)).fetchone()
    finally:
        c.close()
    return None if r is None else (r[0] or "autonomo")


def aplica_130(cliente_id: int, db: str | None = None) -> bool:
    """True si el cliente presenta Modelo 130 (autonomos); False para sociedades o cliente inexistente."""
    return tipo_cliente(cliente_id, db) == "autonomo"
