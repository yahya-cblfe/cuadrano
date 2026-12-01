"""Escaneo de Outlook, Hotmail, Live y Microsoft 365 por Microsoft Graph con el permiso Mail.Read (core.ms_oauth).

Solo lectura: _Graph solo hace GET a graph.microsoft.com (leer por Graph no marca los correos como leídos) y el permiso
no deja escribir aunque se intentara. Recibidos y Enviados (carpetas 'inbox' y 'sentitems'); la primera vez desde
imap_sync.inicio_backfill, después la consulta delta de cada carpeta (su enlace en imap_carpetas.delta) devuelve solo lo
nuevo. Solo se piden los adjuntos de los correos que los tienen, y se guardan los que pueden ser facturas en
sync/<cid>/outlook_* para que los lea core.pipeline.sincronizar. Mismos topes y aislamiento que el correo IMAP."""
import hashlib, time
from datetime import date
from urllib.parse import quote, urlsplit

from core.imap_sync import MAX_CORREOS, MAX_SEG, FALLOS_MAX, _ahora, _fallo

GRAPH = "https://graph.microsoft.com/v1.0"
CARPETAS = ("inbox", "sentitems")
TIMEOUT = 30


class Ocupado(Exception):
    """Graph pide esperar (429/503) o no responde: se sigue en la próxima ejecución, sin contar como fallo."""


class Caducado(Exception):
    """El enlace delta guardado ya no vale (410): la carpeta vuelve a empezar desde la ventana inicial (sin duplicados)."""


class _Graph:
    """Cliente mínimo de Graph: solo GET y solo a graph.microsoft.com."""
    def __init__(self, token: str):
        import requests
        self._s = requests.Session()
        self._s.headers.update({"Authorization": f"Bearer {token}", "Prefer": 'odata.maxpagesize=50, IdType="ImmutableId"'})

    def get(self, ruta: str, params: dict | None = None):
        import requests
        url = ruta if ruta.startswith("https://") else GRAPH + ruta
        if urlsplit(url).hostname != "graph.microsoft.com": raise PermissionError("solo graph.microsoft.com")
        try: r = self._s.get(url, params=params, timeout=TIMEOUT)
        except requests.RequestException: raise Ocupado("red") from None
        if r.status_code in (429, 503, 504) or r.status_code >= 500: raise Ocupado(str(r.status_code))
        if r.status_code in (401, 403): raise PermissionError(str(r.status_code))
        if r.status_code == 410: raise Caducado()
        r.raise_for_status()
        return r


def _guardar_adjuntos(con, cid: int, g: _Graph, mid: str) -> int:
    from core import storage
    from core.formatos import ACEPTADOS
    from core.inbound_email import MAX_ADJUNTOS
    from integrations.google_sync import MAX_BYTES, nombre_seguro
    m = quote(mid, safe="")
    lista = g.get(f"/me/messages/{m}/attachments", {"$select": "id,name,size,contentType,isInline"}).json().get("value", [])
    n = 0
    for a in lista[:MAX_ADJUNTOS]:
        if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or a.get("isInline"): continue   # ni correos adjuntos ni logos
        nombre = nombre_seguro(a.get("name") or "")
        if not nombre or not nombre.lower().endswith(ACEPTADOS) or int(a.get("size") or 0) > MAX_BYTES: continue
        datos = g.get(f"/me/messages/{m}/attachments/{quote(a['id'], safe='')}/$value").content
        if not datos or len(datos) > MAX_BYTES: continue
        h = hashlib.sha256(datos).hexdigest()
        if con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (file_hash=? OR hash=?)", (int(cid), h, h)).fetchone(): continue
        k = f"sync/{int(cid)}/outlook_{h[:8]}_{nombre}"
        if storage.existe(k) or storage.descartado(k): continue
        storage.guardar(k, datos); storage.soltar(k); n += 1
    return n


def _marcar(con, cid: int, carpeta: str, enlace: str | None) -> None:
    con.execute("""INSERT INTO imap_carpetas (cliente_id, carpeta, delta) VALUES (?,?,?)
                   ON CONFLICT (cliente_id, carpeta) DO UPDATE SET delta=excluded.delta""", (int(cid), carpeta, enlace))
    con.commit()


def _escanear(con, cid: int, g: _Graph, carpeta: str, desde: date, fin: float) -> int:
    """Una carpeta por su consulta delta: cada página guardada (nextLink) al terminarla, y al final el deltaLink."""
    r = con.execute("SELECT delta FROM imap_carpetas WHERE cliente_id=? AND carpeta=?", (int(cid), carpeta)).fetchone()
    url, params = (r[0], None) if r and r[0] else (f"/me/mailFolders/{carpeta}/messages/delta",
                                                   {"$select": "hasAttachments,receivedDateTime",
                                                    "$filter": f"receivedDateTime ge {desde.isoformat()}T00:00:00Z"})
    nuevos = bajados = 0
    while url and time.monotonic() < fin and bajados < MAX_CORREOS:
        try: d = g.get(url, params).json(); params = None
        except Caducado:
            _marcar(con, cid, carpeta, None); return nuevos
        for m in d.get("value", []):
            if "@removed" in m or not m.get("hasAttachments") or not m.get("id"): continue
            nuevos += _guardar_adjuntos(con, cid, g, m["id"]); bajados += 1
        sig = d.get("@odata.nextLink")
        _marcar(con, cid, carpeta, sig or d.get("@odata.deltaLink"))
        url = sig   # con el deltaLink se para: lo nuevo, en la próxima ejecución
    return nuevos


def sincronizar_cliente(con, cid: int, enc: str, desde, log=print) -> dict:
    """Como imap_sync.sincronizar_cliente para una cuenta de Microsoft. Nunca lanza."""
    from core import ms_oauth
    from core.pipeline import marcar_sync
    try:
        g = _Graph(ms_oauth.access_token(con, cid, enc))
    except ms_oauth.ErrorMS as e:
        if e.codigo == "red":
            _fallo(con, cid, "red", login=False); log("outlook cliente", cid, "-> ERROR red")
            return {"estado": "error", "nuevos": 0, "error": "red"}
        n = _fallo(con, cid, "credenciales", login=True)
        log("outlook cliente", cid, "-> permiso rechazado", f"({n}/{FALLOS_MAX})")
        return {"estado": "desconectado" if n >= FALLOS_MAX else "auth", "nuevos": 0, "error": "credenciales"}
    except Exception:  # noqa: BLE001  (TOKEN_ENC_KEY cambiada: el token no se puede leer, hay que volver a conectar)
        con.execute("UPDATE imap_cuentas SET estado='desconectado', error='clave' WHERE cliente_id=?", (int(cid),)); con.commit()
        log("outlook cliente", cid, "-> token ilegible: desconectado")
        return {"estado": "desconectado", "nuevos": 0, "error": "clave"}
    con.execute("UPDATE imap_cuentas SET fallos=0, error=NULL WHERE cliente_id=?", (int(cid),)); con.commit()
    fin = time.monotonic() + MAX_SEG
    try:
        d = date.fromisoformat(str(desde)[:10])
        nuevos = sum(_escanear(con, cid, g, c, d, fin) for c in CARPETAS)
        con.execute("UPDATE imap_cuentas SET ultima=? WHERE cliente_id=?", (_ahora(), int(cid))); con.commit()
        marcar_sync(con, cid, "imap")
        log("outlook cliente", cid, "->", nuevos, "adjuntos nuevos")
        return {"estado": "ok", "nuevos": nuevos, "error": None}
    except Exception as e:  # noqa: BLE001  (Graph ocupado, permiso retirado a mitad, respuestas raras)
        codigo = "ocupado" if isinstance(e, Ocupado) else type(e).__name__
        try:
            con.rollback(); _fallo(con, cid, codigo, login=isinstance(e, PermissionError))
        except Exception: pass  # noqa: BLE001
        log("outlook cliente", cid, "-> ERROR", codigo)
        return {"estado": "error", "nuevos": 0, "error": codigo}
