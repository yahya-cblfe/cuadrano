"""Bandeja «No detectadas»: ficheros que no llegaron a ser una fila de facturas.

Hoy el escaneo solo deja una marca vacía (core.storage.marcar_descartado), sin
motivo, fecha ni ids. Esta tabla guarda el motivo y, si nos los pasan, los bytes,
en sync/<cliente>/.nd/<id> (misma raíz que el resto de ficheros, subcarpeta que
listar() no recorre, así el siguiente escaneo no los vuelve a coger).

La copia es de Cuadrano. Borrar, caducar o restaurar borra esos bytes y no toca
Gmail ni Drive. A los 30 días purgar() quita la fila y los bytes.

registrar_descartado(...) lo llama Backend Dev en cada punto de descarte
(docs/wiring_terceros.md). Restaurar relee los bytes con ingest_file(..., forzar=True).
Ese parámetro todavía no existe: docs/no_detectadas_wiring.md dice la firma exacta.
Hasta entonces restaurar no borra la copia.
"""
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
from core import storage
from core.db import PgConn, connect

_SOURCES = ("drive", "gmail", "telegram", "upload", "email")   # upload: subida manual; email: reenvío o buzón IMAP
_DIAS = 30
_LISTO = set()
_PREFIJOS = (
    ("gmail_", "gmail"),
    ("telegram_", "telegram"),
    ("tg_", "telegram"),
)
_NO = ()   # antes: subidas, IMAP y reenvíos no se apuntaban; ahora sí (regla del NIF del titular, también al subir)
_PREFIJOS = _PREFIJOS + (("upload_", "upload"), ("email_", "email"), ("imap_", "email"), ("outlook_", "email"))
MOTIVOS = {
    "repetida": "Ya estaba en Cuadrano (el mismo archivo).",
    "plantilla": "Es una plantilla sin rellenar.",
    "antigua": "Es anterior al periodo que revisamos.",
    "no_es_tuya": "No es una factura tuya.",
    "duplicada": "Es un duplicado de otra factura.",
    "mas_de_10_paginas": "Tiene más de 10 páginas.",
    "demasiado_grande": "Pesa demasiado para ser una factura.",
    "no_parece_factura": "No parece una factura.",
    "formato_no_soportado": "El formato no es compatible.",
    "documento_danado": "El documento está dañado o es demasiado grande por dentro.",
    "descartada": "No se ha guardado como factura.",
    "sin_nif_titular": "Sin NIF del titular.",
    "nif_distinto": "NIF distinto al del titular.",
    "movida": "La quitaste de Facturas.",
    "segun_correcciones": "La mandaste a No detectadas (según tus correcciones).",
    "imagen_correo": "Parece un logo, una firma o una imagen del correo.",
    "ya_descartada": "Ya se descartó antes (el mismo archivo).",
}
RESTAURANDO_MAX_S = 600   # una restauración «en curso» más vieja que esto se da por fallida (la instancia murió)
PURGA_CADA_S = 3600       # purgar() como mucho una vez por hora y cuenta al abrir la lista (antes: en cada apertura)
_PURGADO: dict = {}
_RESTAURAR_A_LA_VEZ = __import__("threading").BoundedSemaphore(2)


class ErrorBin(Exception):
    def __init__(self, status: int, code: str, message_es: str):
        super().__init__(message_es)
        self.status, self.code, self.message_es = status, code, message_es


def _conectar():
    ruta = os.getenv("FACTURAS_DB")
    if not ruta and os.getenv("FACTURAS_TESTING"):
        # en pruebas nunca se toca la base real: cada test debe fijar FACTURAS_DB
        raise RuntimeError("FACTURAS_DB no definida en modo pruebas")
    return connect(ruta or config.DB_PATH)


def _marca(c) -> tuple:
    if isinstance(c, PgConn):
        return ("pg", c._url)
    fila = c.execute("PRAGMA database_list").fetchone()
    return ("sqlite", fila[2] if fila and len(fila) > 2 else "")


def tabla(c) -> None:
    """CREATE TABLE IF NOT EXISTS, en el arranque o en el primer uso. SQLite y Postgres."""
    marca = _marca(c)
    if marca in _LISTO:
        return
    c.execute(
        """CREATE TABLE IF NOT EXISTS no_detectadas (
            id INTEGER PRIMARY KEY,
            cliente_id INTEGER NOT NULL,
            source TEXT NOT NULL,
            name TEXT NOT NULL,
            reason TEXT NOT NULL,
            reason_code TEXT NOT NULL,
            drive_id TEXT,
            gmail_message_id TEXT,
            attachment_id TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            restored_at TEXT
        )"""
    )
    c.execute("CREATE INDEX IF NOT EXISTS idx_no_detectadas_cliente ON no_detectadas (cliente_id, expires_at)")
    from core.db import add_col
    add_col(c, "no_detectadas", "has_copy", "INTEGER")        # 1 = hay copia en sync/<cid>/.nd/ (la lista no pregunta al almacenamiento fila a fila)
    add_col(c, "no_detectadas", "restore_state", "TEXT")      # NULL | restoring | failed (restaurar en segundo plano)
    add_col(c, "no_detectadas", "restore_msg", "TEXT")
    add_col(c, "no_detectadas", "restore_at", "TEXT")
    add_col(c, "no_detectadas", "restore_invoice_id", "TEXT")
    add_col(c, "no_detectadas", "remitente", "TEXT")   # correo del que salió: restaurar olvida la memoria de ese remitente
    c.commit()
    _LISTO.add(marca)


def _con():
    c = _conectar()
    try:
        tabla(c)
    except Exception:
        c.close()
        raise
    return c


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ahora(ahora=None) -> datetime:
    if ahora is None:
        return datetime.now(timezone.utc)
    if isinstance(ahora, datetime):
        return ahora if ahora.tzinfo else ahora.replace(tzinfo=timezone.utc)
    raise TypeError("ahora debe ser datetime")


def _clave_bytes(cliente_id, id_) -> str:
    return f"sync/{int(cliente_id)}/.nd/{int(id_)}"


def _codigo(reason_code) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", str(reason_code or "").strip().lower()).strip("_")
    return (s or "descartada")[:40]


def _txt(v, n: int) -> str | None:
    s = str(v or "").strip()
    return s[:n] or None


def fuente_de_nombre(nombre: str) -> str | None:
    """drive, gmail o telegram según el prefijo del fichero en sync/. None si es una subida, IMAP o reenvío."""
    n = str(nombre or "")
    if n.startswith("drive-"):
        return "drive"
    for prefijo in _NO:
        if n.startswith(prefijo):
            return None
    for prefijo, origen in _PREFIJOS:
        if n.startswith(prefijo):
            return origen
    return "drive"


def ids_de_fichero(cliente_id, nombre) -> tuple[str | None, str | None]:
    """(drive_id, gmail_message_id) si están en los mapas sync/<cid>/.drive y .gmail.

    .drive/<archivo> ya lo escribe integrations.google_sync.recordar_drive (el contenido es el id).
    .gmail/<archivo> no existe todavía: hay que guardarlo con el id COMPLETO del mensaje
    (el nombre del fichero solo lleva 8 caracteres; ver docs/wiring_terceros.md).
    """
    def _leer(clave):
        try:
            if not storage.existe(clave):
                return None
            s = storage.leer(clave).decode("utf-8", "replace").strip()
            return s[:200] or None
        except Exception:
            return None
    base = f"sync/{int(cliente_id)}"
    seguro = Path(str(nombre or "")).name
    return _leer(f"{base}/.drive/{seguro}"), _leer(f"{base}/.gmail/{seguro}")


def _insert_id(c, sql, params) -> int:
    if isinstance(c, PgConn):
        fila = c.execute(sql.rstrip().rstrip(";") + " RETURNING id", params).fetchone()
        return int(fila[0])
    cur = c.execute(sql, params)
    return int(cur.lastrowid)


def _activa(ahora_iso: str):
    return "restored_at IS NULL AND expires_at > ?"


def registrar_descartado(cliente_id, source, name, reason, reason_code, drive_id=None,
                         gmail_message_id=None, attachment_id=None, data=None, remitente=None) -> int:
    """Apunta un descarte y, si vienen, guarda los bytes. Devuelve el id.

    source es drive, gmail o telegram. gmail_message_id es el id COMPLETO del mensaje,
    no los 8 caracteres del nombre del fichero. Si ya hay una fila viva con el mismo
    drive_id o el mismo par (mensaje, adjunto), se reutiliza y no se duplica.
    """
    source = str(source or "").strip().lower()
    if source not in _SOURCES:
        raise ValueError("source debe ser drive, gmail o telegram")
    if data is not None and not isinstance(data, (bytes, bytearray)):
        raise TypeError("data debe ser bytes")
    codigo = _codigo(reason_code)
    motivo = (str(reason or "").strip() or MOTIVOS.get(codigo) or MOTIVOS["descartada"])[:500]
    nombre = (str(name or "").strip() or "documento")[:500]
    drive_id = _txt(drive_id, 200)
    gmail_id = _txt(gmail_message_id, 200)
    adjunto = _txt(attachment_id, 300)
    ahora = datetime.now(timezone.utc).replace(microsecond=0)
    creado, caduca = _iso(ahora), _iso(ahora + timedelta(days=_DIAS))
    c = _con()
    try:
        ya = _buscar_vivo(c, int(cliente_id), source, drive_id, gmail_id, adjunto, creado)
        if ya:
            if data is not None and not storage.existe(_clave_bytes(cliente_id, ya)):
                storage.guardar(_clave_bytes(cliente_id, ya), bytes(data))
                c.execute("UPDATE no_detectadas SET has_copy=1 WHERE id=? AND cliente_id=?", (ya, int(cliente_id))); c.commit()
            if remitente:
                c.execute("UPDATE no_detectadas SET remitente=? WHERE id=? AND cliente_id=? AND remitente IS NULL",
                          (str(remitente)[:200], ya, int(cliente_id))); c.commit()
            return ya
        nuevo = _insert_id(
            c,
            """INSERT INTO no_detectadas (cliente_id, source, name, reason, reason_code, drive_id,
               gmail_message_id, attachment_id, created_at, expires_at, restored_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,NULL)""",
            (int(cliente_id), source, nombre, motivo, codigo, drive_id, gmail_id, adjunto, creado, caduca),
        )
        if remitente:
            c.execute("UPDATE no_detectadas SET remitente=? WHERE id=? AND cliente_id=?",
                      (str(remitente)[:200], nuevo, int(cliente_id)))
        c.commit()
    except Exception:
        c.close()
        raise
    c.close()
    if data is not None:
        storage.guardar(_clave_bytes(cliente_id, nuevo), bytes(data))
        c = _con()
        try: c.execute("UPDATE no_detectadas SET has_copy=1 WHERE id=? AND cliente_id=?", (nuevo, int(cliente_id))); c.commit()
        finally: c.close()
    return nuevo


def _buscar_vivo(c, cliente_id, source, drive_id, gmail_id, adjunto, ahora_iso):
    if source == "drive" and drive_id:
        fila = c.execute(
            "SELECT id FROM no_detectadas WHERE cliente_id=? AND source='drive' AND drive_id=? AND "
            + _activa(ahora_iso),
            (cliente_id, drive_id, ahora_iso),
        ).fetchone()
        return int(fila[0]) if fila else None
    if source == "gmail" and gmail_id:
        fila = c.execute(
            "SELECT id FROM no_detectadas WHERE cliente_id=? AND source='gmail' AND gmail_message_id=? "
            "AND COALESCE(attachment_id, '')=COALESCE(?, '') AND " + _activa(ahora_iso),
            (cliente_id, gmail_id, adjunto, ahora_iso),
        ).fetchone()
        return int(fila[0]) if fila else None
    return None


def purgar(cliente_id=None, ahora=None) -> int:
    """Borra filas caducadas y sus bytes. Con cliente_id, solo los de esa cuenta. Devuelve cuántas."""
    limite = _iso(_ahora(ahora))
    c = _con()
    try:
        if cliente_id is None:
            filas = c.execute(
                "SELECT id, cliente_id FROM no_detectadas WHERE expires_at <= ?", (limite,)
            ).fetchall()
        else:
            filas = c.execute(
                "SELECT id, cliente_id FROM no_detectadas WHERE cliente_id=? AND expires_at <= ?",
                (int(cliente_id), limite),
            ).fetchall()
        for id_, cid in filas:
            c.execute("DELETE FROM no_detectadas WHERE id=? AND cliente_id=?", (int(id_), int(cid)))
        c.commit()
    finally:
        c.close()
    for id_, cid in filas:
        storage.borrar(_clave_bytes(cid, id_))
    return len(filas)


def _purgar_si_toca(cliente_id: int, momento: datetime) -> None:
    """Abrir la lista no purga cada vez (antes: un DELETE y una llamada al almacenamiento por fila caducada en cada apertura);
    el escaneo y la sincronización de cada hora ya purgan. Con una fecha simulada (pruebas) purga siempre."""
    import time as _t
    real = abs((momento - datetime.now(timezone.utc)).total_seconds()) < 60
    if real and _t.time() - _PURGADO.get(int(cliente_id), 0) < PURGA_CADA_S:
        return
    if real: _PURGADO[int(cliente_id)] = _t.time()
    purgar(int(cliente_id), momento)


def _where(cliente_id: int, source, momento: datetime, motivo=None, q=None) -> tuple[str, list]:
    w = "cliente_id=? AND restored_at IS NULL AND expires_at > ?"
    p: list = [int(cliente_id), _iso(momento)]
    if source:
        w += " AND source=?"; p.append(source)
    if motivo:
        w += " AND reason_code=?"; p.append(_codigo(motivo))
    if q and str(q).strip():
        w += " AND UPPER(name) LIKE ?"; p.append(f"%{str(q).strip().upper()[:100]}%")
    return w, p


def _fila_publica(fila, momento: datetime) -> dict:
    id_, src, name, reason, code, created, expires, copia, est, msg, est_at = fila
    if est == "restoring" and est_at and str(est_at) < _iso(momento - timedelta(seconds=RESTAURANDO_MAX_S)):
        est, msg = "failed", "La recuperación se interrumpió. Vuelve a intentarlo."
    d = {"id": str(int(id_)), "source": src, "name": name, "reason": reason, "reasonCode": code, "createdAt": created,
         "date": str(created)[:10],   # la pantalla (redesign/app/lib/api.ts) lee date
         "expiresAt": expires, "hasFile": copia != 0}   # NULL (filas de antes de has_copy): se intenta; restaurar dice si no hay copia
    if est: d["restoreState"] = est
    if est == "failed" and msg: d["restoreMessage"] = msg
    return d


_COLS = "id, source, name, reason, reason_code, created_at, expires_at, has_copy, restore_state, restore_msg, restore_at"


def listar(cliente_id, source=None, ahora=None) -> list[dict]:
    """Vivas (sin restaurar y sin caducar), las más nuevas primero. source filtra el origen. Una consulta, sin preguntar al
    almacenamiento por cada fila (hasFile sale de has_copy)."""
    return pagina(cliente_id, source, ahora=ahora, limit=None)["items"]


def pagina(cliente_id, source=None, ahora=None, limit: int | None = 50, offset: int = 0, motivo=None, q=None) -> dict:
    """{items, total, next, bySource, byReason}: una página (o todas con limit=None) y los recuentos para pestañas y filtros."""
    if source is not None and source not in _SOURCES:
        raise ValueError("source")
    momento = _ahora(ahora)
    _purgar_si_toca(int(cliente_id), momento)
    c = _con()
    try:
        w, p = _where(cliente_id, source, momento, motivo, q)
        sql = f"SELECT {_COLS} FROM no_detectadas WHERE {w} ORDER BY created_at DESC, id DESC"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            filas = c.execute(sql, tuple(p + [int(limit), int(offset)])).fetchall()
            total = int(c.execute(f"SELECT COUNT(*) FROM no_detectadas WHERE {w}", tuple(p)).fetchone()[0])
        else:
            filas = c.execute(sql, tuple(p)).fetchall()
            total = len(filas)
        w0, p0 = _where(cliente_id, None, momento)
        por_src = {s: int(n) for s, n in c.execute(f"SELECT source, COUNT(*) FROM no_detectadas WHERE {w0} GROUP BY source", tuple(p0)).fetchall()}
        por_mot = [{"code": k, "reason": r, "n": int(n)} for k, r, n in c.execute(
            f"SELECT reason_code, MIN(reason), COUNT(*) FROM no_detectadas WHERE {w0} GROUP BY reason_code ORDER BY COUNT(*) DESC", tuple(p0)).fetchall()]
    finally:
        c.close()
    out = {"items": [_fila_publica(f, momento) for f in filas], "total": total, "bySource": por_src, "byReason": por_mot}
    if limit is not None and offset + limit < total:
        out["next"] = str(offset + limit)
    return out


def contar(cliente_id, ahora=None) -> dict:
    """{total, bySource}: para el número de la pestaña, sin traer la lista."""
    momento = _ahora(ahora)
    c = _con()
    try:
        w0, p0 = _where(cliente_id, None, momento)
        por_src = {s: int(n) for s, n in c.execute(f"SELECT source, COUNT(*) FROM no_detectadas WHERE {w0} GROUP BY source", tuple(p0)).fetchall()}
    finally:
        c.close()
    return {"total": sum(por_src.values()), "bySource": por_src}


def borrar(cliente_id, id_) -> bool:
    """Quita la fila y los bytes de Cuadrano. No llama a Gmail ni a Drive. False si no es de esta cuenta."""
    try:
        id_ = int(id_)
    except (TypeError, ValueError):
        return False
    c = _con()
    try:
        fila = c.execute(
            "SELECT id FROM no_detectadas WHERE id=? AND cliente_id=?", (id_, int(cliente_id))
        ).fetchone()
        if not fila:
            return False
        c.execute("DELETE FROM no_detectadas WHERE id=? AND cliente_id=?", (id_, int(cliente_id)))
        c.commit()
    finally:
        c.close()
    storage.borrar(_clave_bytes(cliente_id, id_))
    return True


def vaciar(cliente_id) -> int:
    """«Vaciar lista»: quita todas las vivas de la cuenta (filas y copias) en una llamada. No toca Gmail ni Drive."""
    c = _con()
    try:
        ids = [int(r[0]) for r in c.execute("SELECT id FROM no_detectadas WHERE cliente_id=? AND restored_at IS NULL", (int(cliente_id),)).fetchall()]
        c.execute("DELETE FROM no_detectadas WHERE cliente_id=? AND restored_at IS NULL", (int(cliente_id),))
        c.commit()
    finally:
        c.close()
    for id_ in ids:
        try: storage.borrar(_clave_bytes(cliente_id, id_))
        except Exception: pass  # noqa: BLE001  (la fila ya no está: la copia huérfana la quita la purga)
    return len(ids)


def _ya_en_facturas(cid: int, ruta) -> int | None:
    """rowid de la factura de la cuenta con exactamente estos bytes, o None."""
    import hashlib
    h = hashlib.sha256(Path(ruta).read_bytes()).hexdigest()
    c = _con()
    try:
        r = c.execute("SELECT rowid FROM facturas WHERE cliente_id=? AND (hash=? OR file_hash=?)", (int(cid), h, h)).fetchone()
        return int(r[0]) if r else None
    finally:
        c.close()


def _olvidar_no_detectada(cid: int, fid: int) -> None:
    from core import reglas
    c = _con()
    try:
        f = c.execute("SELECT emisor_nif, emisor_nombre, receptor_nif, receptor_nombre FROM facturas WHERE rowid=? AND cliente_id=?", (fid, cid)).fetchone()
        if f:
            for nif, nom in ((f[0], f[1]), (f[2], f[3])): reglas.quitar_no_detectada(c, cid, nif, nom)
            c.commit()
    except Exception:  # noqa: BLE001  (BD sin la tabla de reglas todavía)
        c.rollback()
    finally:
        c.close()


def _nombre_seguro(name: str) -> str:
    n = Path(str(name or "documento")).name
    n = re.sub(r"^(?:[a-z]+_[0-9a-f]{8}_)+", "", n)   # «gmail_1990676d_Factura…»: al guardar se le vuelve a poner el prefijo
    n = re.sub(r"[^A-Za-z0-9._ ()-]", "_", n).strip(" .")[:150]
    return n or "documento"


def ingerir_pipeline(cliente_id, path, source) -> dict:
    """Relee el fichero saltando plantilla, duplicado, antigua, «no es tuya» y el tope de páginas.

    Exige ingest_file(..., forzar=True). Hoy la firma no lo tiene: no se llama al pipeline
    (así no se vuelve a descartar y no se pierde la copia). El parche está en
    docs/no_detectadas_wiring.md.
    """
    import inspect
    from core.pipeline import ingest_file
    if "forzar" not in inspect.signature(ingest_file).parameters:
        raise ErrorBin(409, "restore_unavailable",
                       "Todavía no se puede forzar la lectura de este documento. Conservamos la copia.")
    return ingest_file(int(cliente_id), path, origen=source, forzar=True)


def _motivo_publico(resultado) -> str:
    if not isinstance(resultado, dict):
        return "No se ha podido recuperar. Conservamos la copia."
    estado = str(resultado.get("estado") or "")
    motivo = str(resultado.get("motivo") or "").strip()
    conocidos = {
        "repetida": "Sigue siendo el mismo archivo que ya tienes.",
        "duplicada": "Sigue siendo un duplicado de otra factura.",
        "antigua": "Sigue siendo anterior al periodo que revisamos.",
        "no es tuya": "Sigue sin ser una factura tuya.",
        "descartada": "Sigue sin poder leerse como factura.",
        "formato no soportado": "El formato no es compatible.",
    }
    if motivo in conocidos:
        return conocidos[motivo]
    if motivo and len(motivo) <= 300 and "\n" not in motivo and "/" not in motivo and "\\" not in motivo and " " in motivo:
        return motivo
    if estado == "limite" and motivo and " " in motivo and "/" not in motivo:
        return motivo
    return "No se ha podido recuperar. Conservamos la copia."


def iniciar_restauracion(cliente_id, id_, ingerir=None, en_hilo: bool | None = None) -> dict:
    """«Restaurar» rápido: comprueba que el documento es de la cuenta y tiene copia, lo marca «recuperando» y lee el documento
    en segundo plano (la IA tarda segundos o minutos). La lista lo muestra como «recuperando»; al acabar desaparece (vuelve a
    Facturas) o queda «failed» con el motivo. Devuelve {ok, state: 'restoring', id}. Errores inmediatos: ErrorBin."""
    try:
        id_ = int(id_)
    except (TypeError, ValueError):
        raise ErrorBin(404, "not_found", "No encontramos ese documento.") from None
    momento = _ahora(None)
    c = _con()
    try:
        fila = c.execute("SELECT restored_at, expires_at, has_copy, restore_state, restore_at FROM no_detectadas WHERE id=? AND cliente_id=?",
                         (id_, int(cliente_id))).fetchone()
        if not fila or fila[0] or str(fila[1]) <= _iso(momento):
            raise ErrorBin(404, "not_found", "No encontramos ese documento.")
        if fila[3] == "restoring" and fila[4] and str(fila[4]) >= _iso(momento - timedelta(seconds=RESTAURANDO_MAX_S)):
            return {"ok": True, "state": "restoring", "id": str(id_), "message_es": "Ya lo estamos recuperando."}
        if fila[2] == 0:
            raise ErrorBin(409, "no_copy", "No guardamos una copia de este archivo, así que no se puede recuperar.")
        n = c.execute("UPDATE no_detectadas SET restore_state='restoring', restore_msg=NULL, restore_at=? WHERE id=? AND cliente_id=? "
                      "AND restored_at IS NULL", (_iso(momento), id_, int(cliente_id))).rowcount
        c.commit()
    finally:
        c.close()
    if not n:
        raise ErrorBin(404, "not_found", "No encontramos ese documento.")

    def trabajo():
        with _RESTAURAR_A_LA_VEZ:   # como mucho 2 a la vez por instancia: el resto espera su turno
            try:
                r = restaurar(cliente_id, id_, ingerir=ingerir)
                _fin_restauracion(cliente_id, id_, None, None, r.get("invoiceId"))
            except ErrorBin as e:
                _fin_restauracion(cliente_id, id_, "failed", e.message_es)
            except Exception as e:  # noqa: BLE001
                from core.llm import IASaturada
                msg = ("La IA está saturada ahora mismo. Vuelve a intentarlo en unos minutos." if isinstance(e, IASaturada)
                       else "No se ha podido recuperar. Conservamos la copia.")
                print("No detectadas: restaurar falló", type(e).__name__, str(e)[:120])
                _fin_restauracion(cliente_id, id_, "failed", msg)
    if en_hilo is None: en_hilo = os.environ.get("FACTURAS_TESTING") != "1"   # en pruebas, en el acto (la BD temporal no sobrevive al test)
    if en_hilo:
        __import__("threading").Thread(target=trabajo, daemon=True, name=f"restaurar-{id_}").start()
    else:   # en el acto: la respuesta ya dice cómo acabó (done con invoiceId, o failed con el motivo)
        trabajo()
        return {"ok": True, "id": str(id_), **estado_restauracion(cliente_id, id_)}
    return {"ok": True, "state": "restoring", "id": str(id_),
            "message_es": "Lo estamos recuperando. Volverá a tus facturas en unos segundos."}


def _fin_restauracion(cliente_id, id_, estado, msg, factura_id=None) -> None:
    c = _con()
    try:
        c.execute("UPDATE no_detectadas SET restore_state=?, restore_msg=?, restore_invoice_id=COALESCE(?, restore_invoice_id) "
                  "WHERE id=? AND cliente_id=?", (estado, msg, factura_id, int(id_), int(cliente_id)))
        c.commit()
    finally:
        c.close()


def estado_restauracion(cliente_id, id_) -> dict:
    """{state: restoring | done | failed | none, message_es?, invoiceId?} para la app (sondeo tras «Restaurar»)."""
    try:
        id_ = int(id_)
    except (TypeError, ValueError):
        raise ErrorBin(404, "not_found", "No encontramos ese documento.") from None
    c = _con()
    try:
        f = c.execute("SELECT restored_at, restore_state, restore_msg, restore_at, restore_invoice_id FROM no_detectadas WHERE id=? AND cliente_id=?",
                      (id_, int(cliente_id))).fetchone()
    finally:
        c.close()
    if not f:
        raise ErrorBin(404, "not_found", "No encontramos ese documento.")
    if f[0]:
        return {"state": "done", "invoiceId": f[4], "message_es": "Restaurada, revísala."}
    if f[1] == "restoring":
        if f[3] and str(f[3]) < _iso(_ahora(None) - timedelta(seconds=RESTAURANDO_MAX_S)):
            return {"state": "failed", "message_es": "La recuperación se interrumpió. Vuelve a intentarlo."}
        return {"state": "restoring"}
    if f[1] == "failed":
        return {"state": "failed", "message_es": f[2] or "No se ha podido recuperar. Conservamos la copia."}
    return {"state": "none"}


def restaurar(cliente_id, id_, ingerir=None, ahora=None) -> dict:
    """Vuelve a ingestar los bytes guardados. Si sale bien, marca restored_at y borra la copia.

    No borra nada en Gmail ni en Drive. ingerir(cid, ruta, source) -> dict es el punto de
    prueba; en la API se usa ingerir_pipeline.
    """
    try:
        id_ = int(id_)
    except (TypeError, ValueError):
        raise ErrorBin(404, "not_found", "No encontramos ese documento.") from None
    momento = _ahora(ahora)
    purgar(int(cliente_id), momento)
    c = _con()
    try:
        fila = c.execute(
            "SELECT source, name, restored_at, expires_at, remitente FROM no_detectadas WHERE id=? AND cliente_id=?",
            (id_, int(cliente_id)),
        ).fetchone()
    finally:
        c.close()
    if not fila or fila[2] or str(fila[3]) <= _iso(momento):
        raise ErrorBin(404, "not_found", "No encontramos ese documento.")
    source, name, remitente = fila[0], fila[1], fila[4]
    source = "drive" if source not in _SOURCES else source
    clave = _clave_bytes(cliente_id, id_)
    if not storage.existe(clave):
        raise ErrorBin(409, "no_copy", "No guardamos una copia de este archivo, así que no se puede recuperar.")
    data = storage.leer(clave)
    destino = Path(tempfile.mkdtemp()) / _nombre_seguro(name)
    from core.pipeline import guardar_para_revisar, marcar_para_revisar
    try:
        destino.write_bytes(data)
        fn = ingerir or ingerir_pipeline
        try:
            resultado = fn(int(cliente_id), str(destino), source)   # forzar=True: ni el hash, ni la regla del NIF, ni las plantillas descartan
        except ErrorBin:
            raise
        except Exception as e:  # noqa: BLE001  (la lectura falló: igual se guarda para revisar, con los campos vacíos)
            print("No detectadas: la lectura al restaurar falló", type(e).__name__, str(e)[:120])
            resultado = {"estado": "error", "motivo": type(e).__name__}
        if isinstance(resultado, dict) and resultado.get("estado") == "pendiente":
            # la IA está saturada y no la ha leído: sin fila vacía; sigue en No detectadas para reintentar en unos minutos
            raise ErrorBin(503, "ai_busy", "La IA está saturada ahora mismo. Vuelve a intentarlo en unos minutos.")
        fid = resultado.get("factura_id") if isinstance(resultado, dict) else None
        leida = bool(fid)
        ya = None if fid else _ya_en_facturas(int(cliente_id), destino)
        if ya:   # el mismo archivo ya es una factura de la cuenta (p. ej. un duplicado de la sincronización): no se toca
            fid = ya
        else:
            if not fid:   # no se pudo leer o no parece factura: queda «por revisar» igualmente (campos vacíos si hace falta)
                fid = guardar_para_revisar(int(cliente_id), destino, source)
            marcar_para_revisar(int(cliente_id), int(fid), leida)   # siempre por revisar: nunca ingreso/gasto sin que el usuario la mire
        if fid: _olvidar_no_detectada(int(cliente_id), int(fid))   # restaurada a mano: esa parte ya no va a No detectadas
        if remitente:
            try:
                from core import ia_documentos
                ia_documentos.olvidar_remitente(int(cliente_id), remitente)
            except Exception:  # noqa: BLE001
                pass
    finally:
        import shutil
        shutil.rmtree(destino.parent, ignore_errors=True)
    c = _con()
    try:
        c.execute(
            "UPDATE no_detectadas SET restored_at=? WHERE id=? AND cliente_id=? AND restored_at IS NULL",
            (_iso(momento), id_, int(cliente_id)),
        )
        c.commit()
    finally:
        c.close()
    storage.borrar(clave)   # la fila de facturas ya existe: ahora sí se quita de No detectadas
    texto = "Restaurada, revísala." if leida else "Restaurada, revísala: no hemos podido leerla, completa los datos."
    return {"ok": True, "estado": "ok", "invoiceId": str(fid), "message_es": texto}
