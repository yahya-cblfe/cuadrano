import re, io
from pathlib import Path
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
import base64, pdfplumber
import socket, time
from core.motor import NIF_RE
from core import storage
from core import no_detectadas
import config
socket.setdefaulttimeout(config.SOCKET_TIMEOUT)

SCOPES = config.GOOGLE_SCOPES   # los que se piden de verdad salen de config.google_scopes() (vacío con GOOGLE_SYNC_ENABLED apagado)
BASE = config.ROOT   # raíz del proyecto
DESTINO = config.SYNC_DIR   # solo STORAGE=local; usa storage.ruta_local("sync/<cid>/...")
CON_NUMERO = re.compile(r"factura\D{0,5}\d+", re.IGNORECASE)

def login(token: str | Path = config.DEFAULT_TOKEN, cid: int | None = None, con=None) -> Credentials:
    """Credenciales OAuth de Google. Modo web: desde la BD (google_tokens) del cliente cid, refrescadas y re-guardadas.
    Modo desktop: desde el fichero token (lo refresca o abre el flujo OAuth local si hace falta).
    Con GOOGLE_SYNC_ENABLED apagado no hay credenciales de Google: RuntimeError."""
    if not config.google_sync_enabled(): raise RuntimeError("Gmail/Drive desactivado (GOOGLE_SYNC_ENABLED)")
    if config.google_auth_mode() == "web":
        from core import google_oauth
        from core.db import connect, init_db
        if cid is None: raise ValueError("GOOGLE_AUTH_MODE=web requiere cid")
        propia = con is None
        con = con or init_db(connect())
        try: creds = google_oauth.cargar(con, cid)
        finally:
            if propia: con.close()
        if creds is None: raise RuntimeError(f"el cliente {cid} no ha conectado Google")
        return creds
    creds = None
    token = Path(token) if Path(token).is_absolute() else BASE / token
    if Path(token).exists():
        creds = Credentials.from_authorized_user_file(token)  # scopes concedidos a ese token
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds = InstalledAppFlow.from_client_secrets_file(str(config.CREDENTIALS_FILE), config.google_scopes()).run_local_server(port=0)
        Path(token).write_text(creds.to_json())
    return creds

def carpeta(cid: int) -> Path:
    """Carpeta local de trabajo de sync/<cid> (datos/sync/<cid> en local; caché temporal en gcs)."""
    return storage.ruta_local(f"sync/{int(cid)}/_", descargar=False).parent

def clave(cid: int, nombre: str) -> str:
    """Clave de almacenamiento de un fichero sincronizado del cliente."""
    return f"sync/{int(cid)}/{nombre_seguro(nombre)}"


MAX_BYTES = 15 * 1024 * 1024   # = ui/upload.MAX_BYTES: una factura nunca pesa más; lo mayor ni se descarga
MAX_PAGINAS = 10                # = pipeline: los PDF más largos se descartan igualmente
PAGINAS_FILTRO = 3              # la cabecera de una factura (NIF, fecha, totales) está en las primeras páginas


def filtro(ruta: Path, nif: str) -> tuple[str, str] | None:
    """Antes de subir el fichero a la cola (y de la IA): (código, motivo) si no hace falta leerlo, o None. Es el filtro de
    texto de core.prefiltro: PDF de más de 10 páginas, o con texto que no parece una factura o no lleva el NIF del titular
    («Sin NIF del titular» / «NIF distinto al del titular»). Un PDF escaneado (sin texto) o una imagen pasan: los lee la IA.
    Antes, un PDF escaneado se descartaba aquí como «No parece una factura» sin llegar a leerse. Solo lee las primeras
    páginas: leer el texto de un PDF de 300 páginas costaba ~3 GB de memoria y tumbaba la sincronización (1 GB)."""
    from core import prefiltro
    try:
        return prefiltro.revisar(ruta, nif)
    except Exception:  # noqa: BLE001  (si no se puede leer, que lo intente la tubería)
        return None


def terminada(ruta: Path, nif: str) -> bool:
    """True si el fichero pasa el filtro (ver filtro()): imagen, escaneo o factura con el NIF del titular."""
    return filtro(ruta, nif) is None


def registrar_descartado(*a, **k):
    """Apunta el descarte en No detectadas. Si falla (BD, almacenamiento) se avisa y el escaneo sigue."""
    try:
        return no_detectadas.registrar_descartado(*a, **k)
    except Exception as e:  # noqa: BLE001
        print("No detectadas: no se pudo apuntar", type(e).__name__, str(e)[:120])


def _mas_de_10(ruta: Path) -> bool:
    """True si el PDF pasa de MAX_PAGINAS. Cierra el documento; si no se puede leer, False."""
    if ruta.suffix.lower() != ".pdf":
        return False
    try:
        with pdfplumber.open(ruta) as pdf:
            return len(pdf.pages) > MAX_PAGINAS
    except Exception:
        return False


def bajar(req, ruta: Path, intentos: int = 3) -> None:
    """Descarga una petición de la API de Drive al fichero, con reintentos."""
    for i in range(intentos):
        try:
            with open(ruta, "wb") as f:
                dl = MediaIoBaseDownload(f, req)
                done = False
                while not done: _, done = dl.next_chunk(num_retries=3)
            return
        except Exception:
            if i == intentos - 1: raise
            time.sleep(5 * (i + 1))
def nombre_seguro(n) -> str:
    """Nombre de fichero sin rutas ni caracteres peligrosos (evita path traversal)."""
    n = Path(str(n or "").replace("\\", "/")).name
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", n).replace("..", "").strip(" .")
    return n[:150] or "adjunto"

def dentro(dest: Path, nombre: str) -> Path:
    """Ruta dest/nombre garantizando que queda dentro de dest."""
    ruta = (dest / nombre).resolve()
    if dest.resolve() not in ruta.parents: raise ValueError(f"ruta fuera de {dest}: {nombre!r}")
    return ruta

DRIVE_MIMES = {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx", "application/vnd.ms-excel": ".xls", "text/csv": ".csv",
               "application/vnd.oasis.opendocument.spreadsheet": ".ods",
               "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
               "application/vnd.oasis.opendocument.text": ".odt", "application/xml": ".xml", "text/xml": ".xml"}

MAX_DRIVE, MAX_CORREOS = 5000, 2000   # tope por sincronización (archivos de Drive / correos por búsqueda)


def _paginas(pedir, clave: str, tope: int, parar=None, avance=None) -> list:
    """Junta las páginas de una llamada list() de Google hasta `tope` elementos."""
    out, tok = [], None
    while len(out) < tope and not (parar and parar()):   # cancelado: no se piden m\u00e1s lotes
        r = pedir(tok)
        out += r.get(clave, []); tok = r.get("nextPageToken")
        if avance: avance(len(out))   # lo encontrado hasta ahora (progreso en vivo)
        if not tok: break
    return out[:tope]


def _quitar_plantillas(ruta: Path) -> int:
    """Google Sheet exportada a PDF: se queda solo con las páginas que no son plantilla (el PDF guardado es una factura)."""
    try:
        from core.formatos import pdf_sin_plantillas
        return pdf_sin_plantillas(ruta)
    except Exception:  # noqa: BLE001  (si no se puede leer, se deja tal cual y sigue el flujo normal)
        return 1


def drive_borrado(cid: int, file_id: str) -> str:
    """Marca (en sync/<cid>/.descartados/) de un fichero de Drive que el usuario borró: va por el id de Drive, así no vuelve
    aunque se renombre, se vuelva a exportar (hojas de cálculo: todas sus pestañas) o cambie de carpeta."""
    return clave(cid, "drive-" + str(file_id))


def id_drive(cid: int, archivo: str) -> str:
    """Clave (en sync/<cid>/.drive/, fuera de listar()) donde se guarda el id de Drive del documento archivo."""
    return f"sync/{int(cid)}/.drive/{nombre_seguro(archivo)}"


def recordar_drive(cid: int, archivo: str, file_id: str) -> None:
    """Guarda qué fichero de Drive es cada documento de sync/ (para recordar el borrado por id)."""
    try: storage.guardar(id_drive(cid, archivo), str(file_id).encode()); storage.soltar(id_drive(cid, archivo))
    except Exception: pass  # noqa: BLE001  (sin el mapa solo se pierde recordar el borrado por id; el nombre sigue valiendo)


class Nuevos(list):
    """Nombres bajados por una fase. completo=False si se paró antes de acabar (cancelado, tiempo, memoria): no se marca como sincronizada."""
    completo = True


def sync_drive(creds: Credentials, cid: int, nif: str, parar=None, avance=None, alnuevo=None, contar=None) -> list[str]:
    """Descarga de Drive los PDF/hojas desde config.scan_desde() que parecen facturas del cliente. Devuelve los nombres nuevos,
    de m\u00e1s reciente a m\u00e1s antiguo (modifiedTime)."""
    drive = build("drive", "v3", credentials=creds)
    q = (f"trashed = false and modifiedTime > '{config.scan_desde().isoformat()}T00:00:00' and (mimeType = 'application/pdf' "
         "or mimeType = 'application/vnd.google-apps.spreadsheet' "
         "or mimeType = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' "
         + "".join(f"or mimeType = '{m}' " for m in DRIVE_MIMES) + ")")
    archivos = _paginas(lambda t: drive.files().list(q=q, fields="nextPageToken, files(id,name,mimeType,size,modifiedTime)", pageSize=1000,
                                                     orderBy="modifiedTime desc", pageToken=t).execute(), "files", MAX_DRIVE, parar,
                     (lambda n: avance("listing", 0, None, n)) if avance else None)
    archivos.sort(key=lambda f: f.get("modifiedTime") or "", reverse=True)   # m\u00e1s recientes primero (orden estable; sin fecha, al final)
    nuevos, dest = Nuevos(), carpeta(cid)
    n = len(archivos)
    vistos = omitidos = fallos = 0
    if avance: avance("downloading", 0, n, n)   # lista completa: ya se conoce el total de Drive
    for i, f in enumerate(archivos):
        if avance: avance("downloading", i, n, n)
        if parar and parar(): nuevos.completo = False; break   # cancelado o tiempo m\u00e1ximo: se conserva lo ya bajado
        if storage.memoria_alta():   # parar limpio antes de que Cloud Run mate la instancia; sigue en la próxima ejecución
            nuevos.completo = False
            print("Drive: memoria alta, sigue en la próxima ejecución", flush=True); break
        vistos += 1; ruta = None; bajado = None
        try:   # tambien las consultas de marcas: un fallo en un fichero no tira toda la fase
            ruta = dentro(dest, nombre_seguro(Path(nombre_seguro(f["name"])).stem) + DRIVE_MIMES.get(f["mimeType"], ".pdf"))
            k = clave(cid, ruta.name)
            ya = storage.descartado(drive_borrado(cid, f["id"])) or storage.existe(k) or storage.descartado(k)   # borrado por el usuario (por id), ya bajado o descartado
        except Exception as e:
            fallos += 1; print("Saltada:", f.get("name"), type(e).__name__, e); continue
        if ya:
            omitidos += 1
            if contar: contar("ya_procesada")
            continue
        if int(f.get("size") or 0) > MAX_BYTES:
            registrar_descartado(cid, "drive", ruta.name, "Pesa demasiado para ser una factura.", "demasiado_grande", drive_id=f["id"])
            if contar: contar("no_detectada", "demasiado_grande", "Pesa demasiado para ser una factura.")
            storage.marcar_descartado(k); continue   # demasiado grande para ser una factura: ni se descarga
        try:
            if f["mimeType"] == "application/pdf" or f["mimeType"] in DRIVE_MIMES:   # tal cual
                bajar(drive.files().get_media(fileId=f["id"]), ruta)
            elif f["mimeType"] == "application/vnd.google-apps.spreadsheet":
                bajar(drive.files().export_media(fileId=f["id"], mimeType="application/pdf"), ruta)   # export: vale con drive.readonly
            else:
                continue   # solo lectura: nunca se crean ni borran archivos en el Drive del usuario
            if f["mimeType"] == "application/vnd.google-apps.spreadsheet" and not _quitar_plantillas(ruta):
                registrar_descartado(cid, "drive", ruta.name, "Es una plantilla sin rellenar.", "plantilla", drive_id=f["id"], data=ruta.read_bytes())
                if contar: contar("no_detectada", "plantilla", "Es una plantilla sin rellenar.")
                ruta.unlink(); storage.marcar_descartado(k); continue   # todas las pestañas son plantillas sin rellenar
            fuera = filtro(ruta, nif)
            if fuera is None:
                storage.subir(k); storage.soltar(k); nuevos.append(ruta.name); bajado = ruta.name   # gcs: fuera de la caché (memoria)
                recordar_drive(cid, ruta.name, f["id"])
            else:
                registrar_descartado(cid, "drive", ruta.name, fuera[1], fuera[0], drive_id=f["id"], data=ruta.read_bytes())
                if contar: contar("no_detectada", fuera[0], fuera[1])
                ruta.unlink(); storage.marcar_descartado(k)
        except Exception as e:
            fallos += 1; bajado = None; print("Saltada:", f["name"], e)
            if contar: contar("error")
            if ruta.exists(): ruta.unlink()
        if bajado and alnuevo: alnuevo(bajado)   # fuera del try: si falla lo de después, el fichero bajado no se borra
    print(f"Drive: {n} listados, {omitidos} ya procesados o descartados, {len(nuevos)} descargados, "
          f"{max(0, vistos - omitidos - fallos - len(nuevos))} descartados al bajar, {fallos} con error", flush=True)
    if avance and not (parar and parar()): avance("downloading", n, n, n)
    return nuevos
from core.formatos import IMG_EXT, TEXTO_EXT, XML_EXT   # imágenes: jpg/png + tiff/heic/webp (mismo filtro)
DOC_EXT = (".pdf",) + TEXTO_EXT + XML_EXT

def _partes(payload):
    for p in payload.get("parts", []) or []:
        yield p
        yield from _partes(p)

INLINE_MIN_BYTES = 30 * 1024   # imagen incrustada: por debajo es logo/firma
INLINE_MIN_LADO = 300          # px del lado corto para imágenes incrustadas
ADJUNTO_MIN_LADO = 400         # px del lado corto para imágenes adjuntas

def imagen_inline(p: dict) -> bool:
    """True si la parte es una imagen incrustada en el cuerpo (Content-ID o Content-Disposition: inline)."""
    hs = {h["name"].lower(): h["value"] for h in p.get("headers", [])}
    return "content-id" in hs or hs.get("content-disposition", "").lower().startswith("inline")

def imagen_valida(inline: bool, size: int, ancho: int | None = None, alto: int | None = None) -> bool:
    """Filtro de imágenes de Gmail. Incrustadas: >= 30 KB y lado corto >= 300 px (descarta logos/firmas).
    Adjuntas: siempre se descargan (sin exigir palabras clave) y solo se descartan si el lado corto < 400 px.
    Sin dimensiones (antes de descargar) solo se aplica el filtro de tamaño."""
    if inline and size < INLINE_MIN_BYTES: return False
    if ancho is None or alto is None: return True
    return min(ancho, alto) >= (INLINE_MIN_LADO if inline else ADJUNTO_MIN_LADO)

def dimensiones(ruta: Path) -> tuple[int, int] | None:
    """(ancho, alto) de la imagen, None si no se puede abrir (o falta Pillow)."""
    try:
        from core.imagenes import abrir
        with abrir(ruta) as im: return im.size
    except Exception: return None

def imagen_pequena(ruta: Path, minimo: int = 400) -> bool:
    """True si la imagen es menor que minimo px por el lado corto (logos, firmas)."""
    try:
        from core.imagenes import abrir
        with abrir(ruta) as im: return min(im.size) < minimo
    except ImportError: return False
    except Exception: return True

def _cabeceras(payload) -> tuple[str, str]:
    hs = {str(h.get("name", "")).lower(): h.get("value", "") for h in (payload or {}).get("headers") or []}
    return str(hs.get("from") or ""), str(hs.get("subject") or "")


def _salto_correo(cid, de, asunto, nombre, source) -> tuple[str, str] | None:
    """(código, motivo) si este adjunto no se baja. Queda en el coste a 0 €, sin sumar el remitente (aún no hay copia)."""
    try:
        from core.correo_filtro import antes_de_bajar, direccion
        salta = antes_de_bajar(cid, de, asunto, nombre)
    except Exception:  # noqa: BLE001
        return None
    if not salta:
        return None
    try:
        from core.db import connect
        from core import ia_documentos
        import config, os
        ruta = os.getenv("FACTURAS_DB")
        if not ruta and os.getenv("FACTURAS_TESTING") == "1":
            raise RuntimeError("FACTURAS_DB")
        c = connect(ruta or config.DB_PATH)
        try:
            # 0 €. No suma el remitente: todavía no hay copia, y restaurar no podría desaprenderlo.
            ia_documentos.apuntar_previo(c, cid, f"{source}:{direccion(de)}:{nombre}"[:300], salta[0], source)
        finally:
            c.close()
    except Exception:  # noqa: BLE001
        pass
    return salta


def sync_gmail(creds: Credentials, cid: int, nif: str, desde=None, parar=None, avance=None, alnuevo=None, contar=None) -> list[str]:
    """Descarga adjuntos PDF/imagen de Gmail (recibidos y enviados desde `desde`, por defecto config.scan_desde())
    que parecen facturas. Devuelve los nombres nuevos, de m\u00e1s reciente a m\u00e1s antiguo (messages.list de Gmail ya viene por fecha
    descendente; se procesa en ese orden)."""
    gmail = build("gmail", "v1", credentials=creds)
    nuevos, dest = Nuevos(), carpeta(cid)
    desde = max(desde or config.scan_desde(), config.scan_desde()).strftime("%Y/%m/%d")
    ya, primera = 0, True   # correos de las consultas anteriores; progreso en vivo (hechos/total por correo)
    for q in ["in:inbox has:attachment (" + " OR ".join("filename:" + e[1:] for e in DOC_EXT + IMG_EXT) + ") after:" + desde,
              "in:sent has:attachment (" + " OR ".join("filename:" + e[1:] for e in DOC_EXT) + ") after:" + desde]:
        msgs = _paginas(lambda t: gmail.users().messages().list(userId="me", q=q, maxResults=500, pageToken=t).execute(num_retries=2),
                        "messages", MAX_CORREOS, parar,
                        (lambda n: avance("listing", ya, None if primera else ya, ya + n)) if avance else None)
        print("Gmail:", len(msgs), "correos para", q[:20], flush=True)
        n = len(msgs)
        if avance: avance("downloading", ya, ya + n, ya + n)
        for i, m in enumerate(msgs):
            if parar and parar(): nuevos.completo = False; return nuevos   # cancelado o tiempo m\u00e1ximo
            if storage.memoria_alta():
                nuevos.completo = False
                print("Gmail: memoria alta, sigue en la próxima ejecución", flush=True); return nuevos
            if i % 20 == 0: print("  correo", i, flush=True)
            if avance: avance("downloading", ya + i, ya + n, ya + n)
            try: full = gmail.users().messages().get(userId="me", id=m["id"]).execute(num_retries=2)
            except Exception as e: print("  saltado", e); continue
            for p in _partes(full["payload"]):
                nombre = p.get("filename", "")
                if not nombre.lower().endswith(DOC_EXT + IMG_EXT): continue
                if not p.get("body", {}).get("attachmentId"): continue
                es_img = nombre.lower().endswith(IMG_EXT)
                inline = es_img and imagen_inline(p); size = p.get("body", {}).get("size", 0)
                if es_img and not imagen_valida(inline, size): continue
                ruta = dentro(dest, f"gmail_{nombre_seguro(m['id'][:8])}_{nombre_seguro(nombre)}")
                k = clave(cid, ruta.name)
                if storage.existe(k) or storage.descartado(k):
                    if contar: contar("ya_procesada")
                    continue
                if size > MAX_BYTES:
                    registrar_descartado(cid, "gmail", nombre, "Pesa demasiado para ser una factura.", "demasiado_grande",
                                         gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"])
                    if contar: contar("no_detectada", "demasiado_grande", "Pesa demasiado para ser una factura.")
                    storage.marcar_descartado(k); continue
                de, asunto = _cabeceras(full.get("payload") or {})
                salta = _salto_correo(cid, de, asunto, nombre, "gmail")
                if salta:
                    from core.correo_filtro import direccion
                    registrar_descartado(cid, "gmail", nombre, salta[1], salta[0],
                                         gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"],
                                         remitente=direccion(de))
                    if contar: contar("no_detectada", salta[0], salta[1])
                    continue   # sin bajar el adjunto y sin IA
                att = gmail.users().messages().attachments().get(userId="me", messageId=m["id"], id=p["body"]["attachmentId"]).execute(num_retries=2)
                ruta.write_bytes(base64.urlsafe_b64decode(att["data"]))
                if es_img:
                    dim = dimensiones(ruta)
                    if dim is None or not imagen_valida(inline, size, *dim): ruta.unlink(); continue
                try:
                    import hashlib
                    from core.db import connect
                    from core import ia_documentos
                    import config as _cfg, os as _os
                    _ruta = _os.getenv("FACTURAS_DB")
                    if not _ruta and _os.getenv("FACTURAS_TESTING") == "1":
                        raise RuntimeError("FACTURAS_DB")
                    _c = connect(_ruta or _cfg.DB_PATH)
                    try: conocido = ia_documentos.ya_descartado(_c, cid, hashlib.sha256(ruta.read_bytes()).hexdigest())
                    finally: _c.close()
                except Exception:  # noqa: BLE001
                    conocido = None
                if conocido:
                    registrar_descartado(cid, "gmail", nombre, "Ya se descartó antes (el mismo archivo).", "ya_descartada",
                                         gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"], data=ruta.read_bytes())
                    if contar: contar("no_detectada", "ya_descartada", "Ya se descartó antes (el mismo archivo).")
                    ruta.unlink(); storage.marcar_descartado(k); continue
                de, asunto = _cabeceras(full.get("payload") or {})
                try:
                    from core import ia_documentos
                    from core.correo_filtro import direccion
                    ia_documentos.recordar_fichero(cid, ruta.name, direccion(de))
                except Exception:  # noqa: BLE001
                    pass
                fuera = filtro(ruta, nif)
                if fuera is None:
                    storage.subir(k); storage.soltar(k); nuevos.append(ruta.name)
                    try:   # id completo del mensaje para No detectadas; si no se puede guardar, no pasa nada
                        storage.guardar(f"sync/{int(cid)}/.gmail/{ruta.name}", m["id"].encode())
                        storage.soltar(f"sync/{int(cid)}/.gmail/{ruta.name}")
                    except Exception as e:  # noqa: BLE001
                        print("  marca de Gmail no guardada", type(e).__name__)
                    if alnuevo: alnuevo(ruta.name)   # se procesa ya (con la marca del id de Gmail guardada)
                else:   # sin IA: el texto ya dice que no es una factura del titular (newsletters, contratos, otro NIF…)
                    from core.correo_filtro import direccion
                    registrar_descartado(cid, "gmail", nombre, fuera[1], fuera[0],
                                         gmail_message_id=m["id"], attachment_id=p["body"]["attachmentId"],
                                         data=ruta.read_bytes(), remitente=direccion(de))
                    if fuera[0] in ("no_parece_factura", "sin_nif_titular", "nif_distinto", "mas_de_10_paginas", "plantilla"):
                        try:
                            from core import ia_documentos
                            ia_documentos.anotar_remitente(cid, de)
                        except Exception:  # noqa: BLE001
                            pass
                    if contar: contar("no_detectada", fuera[0], fuera[1])
                    ruta.unlink(); storage.marcar_descartado(k)
        ya += n; primera = False
        if avance: avance("downloading", ya, ya, ya)
    return nuevos

if __name__ == "__main__":
    import sys
    from core.db import connect
    if "--cliente-id" not in sys.argv: sys.exit("uso: python google_sync.py --cliente-id N")
    cid = int(sys.argv[sys.argv.index("--cliente-id") + 1])
    con = connect(config.DB_PATH)
    try: nif, token = con.execute("SELECT nif, token_google FROM clientes WHERE id=?", (cid,)).fetchone()
    finally: con.close()
    c = login(token, cid=cid)
    print("Drive:", sync_drive(c, cid, nif))
    print("Gmail:", sync_gmail(c, cid, nif))
