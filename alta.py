"""Alta de cliente: python alta.py "Nombre" NIF "negocio" [token_google.json] [telegram_chat_id]"""
import sys
from pipeline import db
if len(sys.argv) < 4:
    sys.exit(__doc__)
nombre, nif, negocio = sys.argv[1:4]
token = sys.argv[4] if len(sys.argv) > 4 else None
chat = sys.argv[5] if len(sys.argv) > 5 else None
c = db()
nif = nif.upper().replace("-", "").replace(" ", "")
c.execute("INSERT OR IGNORE INTO clientes (nombre,nif,negocio,token_google) VALUES (?,?,?,?)", (nombre, nif, negocio, token))
if chat:
    cid = c.execute("SELECT id FROM clientes WHERE nif=?", (nif,)).fetchone()[0]
    c.execute("INSERT OR REPLACE INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (int(chat), cid))
c.commit()
print(c.execute("SELECT id, nombre, nif, negocio FROM clientes WHERE nif=?", (nif,)).fetchone())
