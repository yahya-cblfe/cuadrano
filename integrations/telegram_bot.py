import asyncio, os, logging, shutil, tempfile
from pathlib import Path
from dotenv import load_dotenv
from core.formatos import ACEPTADOS
from telegram.ext import Application, CommandHandler, MessageHandler, filters
from core.pipeline import ingest_file, db, marcar_sync, cliente_por_chat, vincular_chat, cliente_de_codigo
from core.google_oauth import es_pro
from integrations.google_sync import nombre_seguro

import config
config.load_env()
log = logging.getLogger("telegram_bot")
logging.basicConfig(level=logging.INFO)
for _n in ("httpx", "httpcore", "telegram.request"):
    logging.getLogger(_n).setLevel(logging.WARNING)

def respuesta(r: dict, nombre: str, con=None) -> str:
    """Texto de respuesta según el resultado de ingest_file (escapes \\u para evitar mojibake)."""
    e, mot = r.get("estado"), r.get("motivo")
    if e == "ok":
        fila = con.execute("SELECT numero, total, cuadra, motivo FROM facturas WHERE rowid=?", (r["factura_id"],)).fetchone() if con and r.get("factura_id") else None
        num, tot, cua, mf = (fila or ("?", None, 1, ""))
        if mot == "no_factura":
            return ("\U0001f4c1 Guardado en \u00abNo son facturas\u00bb, no cuenta en los totales. Si s\u00ed es una factura, "
                    "pulsa \u00abS\u00ed es una factura\u00bb en Todas las facturas, en la web.")
        if mot == "descartar":
            return f"\U0001f9fe Ticket guardado como no del negocio, como nos dijiste: no cuenta ({float(tot or 0):.2f} \u20ac)."
        txt = f"\u2705 Factura guardada: {num or '?'} \u00b7 {float(tot or 0):.2f} \u20ac"
        if mot == "revisar" and "ticket sin tu nif" in str(mf or "").lower():
            return txt + " (ticket sin tu NIF: dinos en la web si es un gasto del negocio)"
        return txt + (" (pendiente de revisar)" if mot == "revisar" or not cua else "")
    if e == "duplicado": return "\u2139\ufe0f Ya la ten\u00edas: duplicado"
    if e == "limite": return "\u23f8\ufe0f " + (mot or "L\u00edmite de IA alcanzado")
    if e == "descartado":
        return "\u274c Descartada: " + (mot if mot and mot not in ("descartada",) else "no es una factura")
    if e == "pendiente": return "\u23f3 " + (mot or "La leeremos en la pr\u00f3xima hora")
    return f"\u26a0\ufe0f Error al procesar {nombre}, int\u00e9ntalo de nuevo"

# Telegram es del plan Pro (la prueba de 14 días cuenta). A una cuenta Gratis ni se le vincula ni se le procesan ficheros;
# lo ya vinculado queda en pausa (no se borra) y se reanuda al volver a ser Pro.
UPSELL = ("\U0001f512 Enviar facturas por Telegram es del plan Pro. Mira los planes en app.cuadrano.com. "
          "Mientras tanto puedes subirlas a mano en la web o reenviarlas por email.")

_TURNO: dict = {"loop": None, "lock": None}

def _turno() -> asyncio.Lock:
    """Un fichero cada vez (IA, memoria y CPU de la instancia): los demas esperan 'en cola'. Un candado por bucle de eventos."""
    bucle = asyncio.get_running_loop()
    if _TURNO["loop"] is not bucle: _TURNO.update(loop=bucle, lock=asyncio.Lock())
    return _TURNO["lock"]

async def _avisar(m, texto: str):
    """Respuesta inmediata al recibir; si falla, no impide procesar el fichero."""
    try: return await m.reply_text(texto)
    except Exception:  # noqa: BLE001
        log.warning("telegram: no se pudo enviar el acuse de recibo"); return None

def _tipo_chat(m) -> str:
    """'private' | 'group' | 'supergroup' | 'channel' | ''. Sin objeto chat, un id negativo es un grupo."""
    chat = getattr(m, "chat", None)
    tipo = getattr(chat, "type", None) if chat is not None else None
    if tipo: return str(tipo)
    try: return "group" if int(getattr(m, "chat_id", 0) or 0) < 0 else ""
    except (TypeError, ValueError): return ""

def _es_grupo(m) -> bool:
    return _tipo_chat(m) in ("group", "supergroup")

def _es_canal(m) -> bool:
    return _tipo_chat(m) == "channel"

def menciona_al_bot(m) -> bool:
    """True si el texto nombra al bot (@usuario). Fotos y PDFs no: los trata recibir. Los comandos, /start."""
    if m is None or getattr(m, "document", None) or getattr(m, "photo", None): return False
    texto = getattr(m, "text", None) or ""
    if not texto or texto.startswith("/"): return False
    user = (config.telegram_bot_username() or "").strip().lstrip("@").lower()
    if not user: return False
    if f"@{user}" in texto.lower(): return True
    for ent in getattr(m, "entities", None) or []:
        if getattr(ent, "type", None) != "text_mention": continue
        u = getattr(getattr(ent, "user", None), "username", None) or ""
        if u.lower() == user: return True
    return False

def _texto_vinculado(m) -> str:
    if _es_grupo(m):
        return ("\u2705 Grupo vinculado a tu cuenta. Enviad fotos o PDFs de las facturas"
                " (mencionad al bot, o hacedlo administrador del grupo).")
    return "\u2705 Telegram vinculado. Env\u00edame fotos o PDFs de tus facturas y las guardo en Cuadrano."

def _texto_ya(m) -> str:
    if _es_grupo(m): return "Este grupo ya est\u00e1 vinculado. Enviad fotos o PDFs de las facturas."
    return "Este chat ya est\u00e1 vinculado. Env\u00edame tus facturas."

def _texto_sin_vincular(m, verbo: str) -> str:
    """verbo: 'vincular' (aún no) o 'no' (llegó un fichero a un chat suelto)."""
    if _es_grupo(m):
        return ("Este grupo no est\u00e1 vinculado. Pulsa \u00abA\u00f1adir a un grupo\u00bb en Fuentes, dentro de Cuadrano."
                if verbo == "no" else
                "Para vincular este grupo, pulsa \u00abA\u00f1adir a un grupo\u00bb en Fuentes, dentro de Cuadrano.")
    if verbo == "no":
        return "Este chat no est\u00e1 vinculado. Pulsa \u00abVincular Telegram\u00bb en Fuentes, dentro de Cuadrano."
    return "Para vincular este chat, pulsa \u00abVincular Telegram\u00bb en Fuentes, dentro de Cuadrano."

async def _editar(aviso, texto: str) -> None:
    try:
        if aviso is not None: await aviso.edit_text(texto)
    except Exception: pass  # noqa: BLE001  (el resultado llega igualmente en un mensaje nuevo)

def _ingerir(cid: int, ruta: Path) -> dict:
    """En un hilo (ingest_file bloquea minutos con la IA): conexion propia, no la del bucle de eventos."""
    c = db()
    try:
        r = ingest_file(cid, ruta, origen="telegram", con=c)
        marcar_sync(c, cid, "telegram")
        if r.get("estado") == "ok":
            from core import avisos
            avisos.tras_entrada(c, cid, r.get("factura_id"), "telegram")
        return r
    finally:
        c.close()

async def start(update, context) -> None:
    """/start <código>: vincula este chat (o el grupo, si llega por ?startgroup=) a la cuenta que generó el código."""
    m = update.message
    if m is None or _es_canal(m): return
    con = db()
    try:
        cod = (context.args or [""])[0]
        dueno = cliente_de_codigo(con, cod) if cod else None
        if dueno is not None and not es_pro(con, dueno):   # sin canjear el código: al hacerse Pro sigue valiendo (si no ha caducado)
            await m.reply_text(UPSELL)
        elif cod and vincular_chat(con, m.chat_id, cod) is not None:
            await m.reply_text(_texto_vinculado(m))
        elif (vinc := cliente_por_chat(con, m.chat_id)) is not None and not es_pro(con, vinc):
            await m.reply_text(UPSELL)
        elif vinc is not None:
            await m.reply_text(_texto_ya(m))
        else:
            await m.reply_text(_texto_sin_vincular(m, "vincular"))
    finally:
        con.close()

async def recibir(update, context) -> None:
    """Handler: descarga el documento/foto de un chat o grupo registrado, lo ingesta para su cliente y responde el resultado real.
    En un grupo con modo privacidad Telegram solo entrega la foto o el PDF si mencionan al bot, si responden a un mensaje suyo
    o si el bot es administrador. El resto de la conversación no llega, y si llega (admin) no se responde."""
    m = update.message
    if m is None or _es_canal(m): return
    log.info("telegram: mensaje recibido (%s)", "documento" if m.document else "foto" if m.photo else "otro")   # sin contenido ni ids
    con = db()
    try:
        cid = cliente_por_chat(con, m.chat_id)
        if cid is None:
            log.warning("chat %s no registrado en telegram_chats; mensaje ignorado", m.chat_id)
            await m.reply_text(_texto_sin_vincular(m, "no"))
            return
        if not es_pro(con, cid):   # Gratis: en pausa, no se descarga ni se procesa nada
            await m.reply_text(UPSELL)
            return
        if m.document:
            f, nombre = m.document, nombre_seguro(m.document.file_name)
        elif m.photo:
            f, nombre = m.photo[-1], nombre_seguro(f"foto_{m.photo[-1].file_unique_id}.jpg")
        else:
            return
        if not nombre.lower().endswith(ACEPTADOS):
            try:
                from core.no_detectadas import registrar_descartado
                registrar_descartado(cid, "telegram", nombre, "El formato no es compatible.", "formato_no_soportado")
            except Exception as e:  # noqa: BLE001
                print("No detectadas: no se pudo apuntar", type(e).__name__)
            await m.reply_text("\u274c Descartada: formato no soportado")
            return
        con.rollback()   # sin transaccion abierta mientras espera turno y procesa
        en_cola = _turno().locked()   # otro fichero se esta procesando ahora mismo
        aviso = await _avisar(m, "\U0001f4e5 Recibida: " + ("en cola" if en_cola else "procesando") + "\u2026")   # al instante, antes de descargar
        async with _turno():
            if en_cola: await _editar(aviso, "\U0001f4e5 Recibida: procesando\u2026")
            tmp = Path(tempfile.mkdtemp()) / nombre
            try:
                await (await f.get_file()).download_to_drive(tmp)
                r = await asyncio.to_thread(_ingerir, cid, tmp)
            except Exception as e:
                log.exception("error procesando %s", nombre)
                r = {"estado": "error", "motivo": type(e).__name__}
            finally:
                shutil.rmtree(tmp.parent, ignore_errors=True)
        log.info("telegram %s -> %s", nombre, r)
        await m.reply_text(respuesta(r, nombre, con))
    finally:
        con.close()

async def mencion(update, context) -> None:
    """En un grupo, un mensaje que nombra al bot (sin foto ni PDF): dice cómo enviar la factura. No llama a la IA."""
    m = update.message
    if not menciona_al_bot(m) or _es_canal(m): return
    con = db()
    try:
        cid = cliente_por_chat(con, m.chat_id)
        if cid is None:
            await m.reply_text(_texto_sin_vincular(m, "no")); return
        if not es_pro(con, cid):
            await m.reply_text(UPSELL); return
        await m.reply_text("Env\u00edame una foto o un PDF y lo guardo en Cuadrano.")
    finally:
        con.close()

if __name__ == "__main__":
    tok = config.telegram_token()
    if not tok: raise SystemExit("Falta TELEGRAM_TOKEN en .env")
    app = Application.builder().token(tok).concurrent_updates(True).build()   # varios mensajes a la vez: el acuse sale al instante
    app.add_handler(CommandHandler("start", start))   # también /start@bot en el grupo (el deep link ?startgroup=)
    # Modo privacidad: solo fotos, documentos, /start y menciones. El texto del grupo que no nombra al bot no se responde.
    app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO, recibir))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, mencion))
    if config.telegram_mode() == "webhook":   # Cloud Run: servicio propio, escucha en $PORT
        url, secret = config.telegram_webhook_url(), config.telegram_webhook_secret()
        if not url or not secret: raise SystemExit("webhook requiere TELEGRAM_WEBHOOK_URL y TELEGRAM_WEBHOOK_SECRET")
        # PTB rechaza (403) peticiones cuyo X-Telegram-Bot-Api-Secret-Token no coincide con secret_token
        app.run_webhook(listen="0.0.0.0", port=int(os.getenv("PORT", "8080")), url_path="telegram",
                        webhook_url=url.rstrip("/") + "/telegram", secret_token=secret,
                        allowed_updates=["message"], drop_pending_updates=False)
    else:
        app.run_polling()
