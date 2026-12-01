"""Correo conectado por IMAP con una contraseña de aplicación (Gmail, Outlook, Yahoo u otro servidor).

Conexión: solo IMAP sobre SSL en el puerto 993 con el certificado verificado, nunca en claro. El servidor se deduce del
dominio del correo (servidor) o se escribe a mano (avanzado), y nunca puede ser una dirección interna (127.0.0.1, 10.x,
metadatos...). La contraseña se prueba antes de guardarla y se guarda cifrada con Fernet (TOKEN_ENC_KEY, como los tokens
de Google): nunca se escribe en logs ni vuelve a la UI, y desconectar() la borra al momento.

Escaneo (core.pipeline.sincronizar: cuadrano-sync cada hora y «Sincronizar ahora»), solo lectura: Recibidos y Enviados se
abren con EXAMINE y solo se piden SEARCH y FETCH con BODY.PEEK (_SoloLectura), así que nunca se borra, mueve ni marca un
correo. La primera vez, desde el inicio del año o del trimestre anterior (lo que sea antes); después, solo lo nuevo
(UIDVALIDITY + último UID por carpeta). Los adjuntos que pueden ser facturas quedan en sync/<cid>/imap_* y los lee
sincronizar() como los de Gmail/Drive. Cada cuenta va aislada (timeouts, errores); tras FALLOS_MAX inicios de sesión
rechazados seguidos queda 'desconectado' y la app pide volver a conectar.

Outlook/Hotmail/Live se conectan por IMAP (outlook.office365.com:993) con una contraseña de aplicación. La alternativa
con la cuenta de Microsoft (core.ms_oauth, tipo 'microsoft', escaneo por Graph en core.ms_mail) está detrás de
MS_OAUTH_ENABLED, apagada por defecto: así ni se ofrece ni se escanea."""
import email, hashlib, imaplib, ipaddress, logging, re, socket, ssl, time
from datetime import date, datetime, timezone
from email import policy

import config

PUERTO = 993
TIMEOUT = 30            # s por operación de red
MAX_SEG = 240           # s por cuenta y ejecución; lo que falte, en la siguiente
MAX_CORREOS = 200       # correos descargados por carpeta y ejecución
MAX_CORREO_BYTES = 25_000_000
LOTE = 100
FALLOS_MAX = 3
MAX_CONEXIONES_HORA = 10   # pruebas de conexión por cuenta y hora: Cuadrano no sirve para probar contraseñas ajenas
log = logging.getLogger("imap_sync")
_MESES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_EMAIL = re.compile(r"^[^@\s\"]+@((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})$")
_HOST = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_LIST = re.compile(rb'^\((?P<f>[^)]*)\)\s+(?:"(?:[^"\\]|\\.)*"|NIL)\s+(?P<n>.+)$', re.I)
_ENVIADOS = ("[gmail]/enviados", "[gmail]/sent mail", "[google mail]/sent mail", "[google mail]/enviados", "sent", "sent items",
             "sent messages", "sent mail", "enviados", "elementos enviados", "inbox.sent", "inbox.enviados")
_SOLO_TEXTO = ("text/plain", "text/html", "multipart/alternative")   # sin adjuntos: ni se descargan

MENSAJES = {
    "correo": "Escribe un correo válido (por ejemplo, ana@gmail.com).",
    "servidor": "No reconocemos el servidor de tu correo: abre «Avanzado» y escribe el servidor IMAP de tu proveedor.",
    "host": "Ese servidor no es válido. Escribe solo su nombre, por ejemplo imap.tudominio.com.",
    "puerto": "Solo nos conectamos con cifrado SSL, en el puerto 993. Las conexiones sin cifrar no se admiten.",
    "red": "No hemos podido conectar con {host}. Revisa el servidor o inténtalo en unos minutos.",
    "ssl": "La conexión segura con {host} ha fallado (su certificado no es válido). Revisa el servidor.",
    "credenciales": "El correo o la contraseña no son correctos. Pega la contraseña de aplicación, no la que usas para entrar en tu correo.",
    "imap": "Tu correo no tiene el acceso IMAP activado. En Gmail: Ajustes → Ver todos los ajustes → Reenvío y correo POP/IMAP → Habilitar IMAP.",
    "doble_factor": "Tu correo pide una contraseña de aplicación: activa la verificación en dos pasos y crea una "
                    "(en Gmail, en myaccount.google.com/apppasswords). Tu contraseña normal no sirve.",
    "servidor_error": "El servidor de correo ha respondido con un error. Inténtalo en unos minutos.",
    "demo": "No disponible en la demo.",
    "limite": "Demasiados intentos de conexión. Espera una hora y vuelve a probar.",
    "clave": "La conexión de correo no está disponible todavía. Mientras, usa el reenvío por email.",
    "microsoft": "Outlook, Hotmail y Live ya no aceptan contraseñas de aplicación: pulsa «Conectar con Microsoft» y entra con tu cuenta.",
}
_PISTAS = {"outlook.office365.com": " En Outlook, Hotmail o Live: activa la verificación en dos pasos en account.microsoft.com → "
                                     "Seguridad y crea ahí una contraseña de aplicación. Si aun así no entra, usa el reenvío por email.",
           "imap.mail.yahoo.com": " En Yahoo, créala en Seguridad de la cuenta → Generar contraseña de aplicación."}


class ErrorIMAP(Exception):
    """Error para el usuario: codigo es una clave de MENSAJES."""
    def __init__(self, codigo: str, host: str = ""):
        super().__init__(codigo); self.codigo, self.host = codigo, host

    def mensaje(self) -> str:
        m = MENSAJES.get(self.codigo, MENSAJES["servidor_error"]).format(host=self.host or "el servidor")
        return m + (_PISTAS.get(self.host, "") if self.codigo == "credenciales" else "")


def servidor(correo: str) -> str | None:
    """Servidor IMAP por el dominio del correo (Gmail, Outlook/Hotmail/Live, Yahoo), o None (hay que escribirlo)."""
    m = _EMAIL.match((correo or "").strip().lower())
    if not m: return None
    d = m.group(1); base = d.split(".")[0]
    if d in ("gmail.com", "googlemail.com"): return "imap.gmail.com"
    if base in ("outlook", "hotmail", "live", "msn"): return "outlook.office365.com"
    if base in ("yahoo", "ymail", "rocketmail"): return "imap.mail.yahoo.com"
    return None


def inicio_backfill(hoy: date) -> date:
    """Primera conexión: el año en curso más el trimestre anterior (en enero-marzo, desde el 1 de octubre del año pasado)."""
    q = (hoy.month - 1) // 3
    anterior = date(hoy.year, (q - 1) * 3 + 1, 1) if q else date(hoy.year - 1, 10, 1)
    return min(date(hoy.year, 1, 1), anterior)


def clasificar(e: Exception) -> str:
    """Código de MENSAJES para un inicio de sesión rechazado (textos reales de Gmail, Outlook y Yahoo)."""
    t = str(e).lower()
    if "imap" in t and ("not enabled" in t or "disabled" in t or "enable" in t): return "imap"
    if any(s in t for s in ("application-specific password", "app password", "webalert", "web browser", "2-step", "two-step")):
        return "doble_factor"
    return "credenciales"


# ---------- conexión ----------
def _contexto() -> ssl.SSLContext:
    ctx = ssl.create_default_context()   # verifica el certificado y el nombre del servidor
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _ip_publica(host: str) -> str:
    """IP del servidor, solo si todas sus direcciones son públicas (nunca la red interna ni los metadatos de Cloud Run)."""
    try: infos = socket.getaddrinfo(host, PUERTO, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError): raise ErrorIMAP("red", host) from None
    ips = [i[4][0] for i in infos]
    if not ips or any(not ipaddress.ip_address(ip.split("%")[0]).is_global for ip in ips): raise ErrorIMAP("host")
    return next((ip for ip in ips if ":" not in ip), ips[0])


class _IMAPSSL(imaplib.IMAP4_SSL):
    """IMAP4_SSL hacia la IP ya comprobada (no se vuelve a resolver el nombre) con el certificado del host verificado."""
    def __init__(self, host: str, ip: str):
        self._ip = ip
        super().__init__(host, PUERTO, ssl_context=_contexto(), timeout=TIMEOUT)

    def _create_socket(self, timeout):
        s = socket.create_connection((self._ip, self.port), timeout)
        return self.ssl_context.wrap_socket(s, server_hostname=self.host)


def _abrir(host: str, puerto: int):
    """Conexión IMAP cifrada. ErrorIMAP si el puerto no es 993, el servidor no vale o no responde."""
    if int(puerto or 0) != PUERTO: raise ErrorIMAP("puerto")
    host = (host or "").strip().lower().rstrip(".")
    if not _HOST.match(host): raise ErrorIMAP("host")
    ip = _ip_publica(host)
    try: return _IMAPSSL(host, ip)
    except ssl.SSLError: raise ErrorIMAP("ssl", host) from None
    except (OSError, imaplib.IMAP4.error): raise ErrorIMAP("red", host) from None


class _SoloLectura:
    """Lo único que Cuadrano le pide al servidor: LOGIN, LIST, EXAMINE, UID SEARCH, UID FETCH con BODY.PEEK y LOGOUT.
    Cualquier otra orden (STORE, COPY, MOVE, EXPUNGE, DELETE, SELECT con escritura...) ni se envía."""
    def __init__(self, m): self._m = m

    def login(self, correo, clave): return self._m.login(correo, clave)
    def list(self): return self._m.list()
    def select(self, carpeta): return self._m.select(carpeta, readonly=True)   # EXAMINE
    def response(self, codigo): return self._m.response(codigo)

    def uid(self, orden: str, *args):
        orden = orden.upper()
        if orden not in ("SEARCH", "FETCH"): raise PermissionError(f"IMAP {orden}: solo lectura")
        if orden == "FETCH" and re.search(r"(?<!\.PEEK)\bBODY\[|\bRFC822(?!\.SIZE)", " ".join(map(str, args)), re.I):
            raise PermissionError("FETCH sin PEEK marcaría el correo como leído")
        return self._m.uid(orden, *args)

    def logout(self):
        try: self._m.logout()
        except Exception: pass  # noqa: BLE001


def _entrar(m, correo: str, clave: str, host: str) -> None:
    try: m.login(correo, clave)
    except imaplib.IMAP4.error as e: raise ErrorIMAP(clasificar(e), host) from None


def _q(carpeta: str) -> str:
    return '"' + carpeta.replace("\\", "\\\\").replace('"', '\\"') + '"'


def carpetas(m) -> list[str]:
    """INBOX y Enviados: la carpeta con la marca \\Sent (SPECIAL-USE); si ningún servidor la marca, por su nombre
    (Gmail: «[Gmail]/Enviados» o «[Gmail]/Sent Mail»)."""
    typ, data = m.list()
    lista = []
    for d in data or [] if typ == "OK" else []:
        lit = None
        if isinstance(d, tuple): d, lit = d
        if not isinstance(d, bytes) or not (x := _LIST.match(d.strip())): continue
        flags = x.group("f").decode("ascii", "replace").lower().split()
        if "\\noselect" in flags or "\\nonexistent" in flags: continue
        n = lit if lit is not None else x.group("n").strip()
        if lit is None and n.startswith(b'"') and n.endswith(b'"'): n = re.sub(rb"\\(.)", rb"\1", n[1:-1])
        lista.append((flags, n.decode("ascii", "replace")))
    env = next((n for f, n in lista if "\\sent" in f), None) or next((n for _, n in lista if n.lower() in _ENVIADOS), None)
    return ["INBOX"] + ([env] if env and env.upper() != "INBOX" else [])


# ---------- cuentas ----------
def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _datos(correo: str, clave: str, host: str | None, puerto: int) -> tuple[str, str, str]:
    """(correo, contraseña, servidor) normalizados, o ErrorIMAP con lo que falta o no vale (sin conectar a nada)."""
    from core import ms_oauth
    correo = (correo or "").strip().lower()
    host = (host or "").strip().lower().rstrip(".") or servidor(correo) or ""
    clave = re.sub(r"\s", "", clave or "") if host == "imap.gmail.com" else (clave or "").strip()   # Gmail la muestra en 4 grupos
    if not _EMAIL.match(correo): raise ErrorIMAP("correo")
    if not host: raise ErrorIMAP("servidor")
    if host == "outlook.office365.com" and ms_oauth.disponible(): raise ErrorIMAP("microsoft")   # con MS_OAUTH_ENABLED
    if int(puerto or 0) != PUERTO: raise ErrorIMAP("puerto")
    if not clave: raise ErrorIMAP("credenciales", host)
    return correo, clave, host


def probar(correo: str, clave: str, host: str | None = None, puerto: int = PUERTO) -> dict:
    """Prueba sin guardar nada (API: POST /sources/imap/test): entra en solo lectura, dice qué carpetas se escanearían y
    cuántos correos hay que mirar desde el inicio de la ventana (en Gmail, solo los que llevan adjuntos).
    {'ok': True, 'found': n, 'folders': [...]}; ErrorIMAP (con .mensaje()) si no entra."""
    correo, clave, host = _datos(correo, clave, host, puerto)
    try: m = _SoloLectura(_abrir(host, puerto))
    except (OSError, imaplib.IMAP4.error): raise ErrorIMAP("red", host) from None
    try:
        _entrar(m, correo, clave, host)
        cs, n, desde = carpetas(m), 0, _fecha(inicio_backfill(date.today()))
        for c in cs:
            if m.select(_q(c))[0] != "OK": continue
            typ, data = m.uid("SEARCH", "SINCE", desde, *(["X-GM-RAW", '"has:attachment"'] if host == "imap.gmail.com" else []))
            n += len((data[0] or b"").split()) if typ == "OK" and data else 0
        return {"ok": True, "found": n, "folders": cs}
    except (imaplib.IMAP4.error, OSError): raise ErrorIMAP("servidor_error", host) from None
    finally: m.logout()


def conectar(cid: int, correo: str, clave: str, host: str | None = None, puerto: int = PUERTO, con=None) -> dict:
    """Prueba el acceso (LOGIN + Recibidos en solo lectura) y, si entra, guarda la cuenta con la contraseña cifrada.
    {'ok': True} o {'ok': False, 'error': mensaje en español}. La contraseña nunca se devuelve ni se escribe en logs."""
    from core.pipeline import db, es_demo
    correo = (correo or "").strip().lower()
    host = (host or "").strip().lower().rstrip(".") or servidor(correo) or ""
    propia = con is None
    con = con or db()
    try:
        if es_demo(con, cid): raise ErrorIMAP("demo")
        correo, clave, host = _datos(correo, clave, host, puerto)
        if not config.token_enc_key(): raise ErrorIMAP("clave")
        from core import auth as _auth
        _auth._fallos_tabla(con)   # la API la crea al arrancar (core.esquema)
        if con.execute("SELECT COUNT(*) FROM login_fallos WHERE clave=? AND ts>=?", (f"imap:{int(cid)}", time.time() - 3600)).fetchone()[0] \
                >= MAX_CONEXIONES_HORA: raise ErrorIMAP("limite")
        con.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (f"imap:{int(cid)}", time.time())); con.commit()
        m = _SoloLectura(_abrir(host, puerto))
        try:
            _entrar(m, correo, clave, host)
            if m.select(_q("INBOX"))[0] != "OK": raise ErrorIMAP("servidor_error", host)
            carpetas(m)
        except (imaplib.IMAP4.error, OSError): raise ErrorIMAP("servidor_error", host) from None
        finally: m.logout()
        guardar_cuenta(con, cid, correo, host, PUERTO, clave)
        log.info("imap: cliente %s conectado (%s)", int(cid), host)
    except (ErrorIMAP, OSError, imaplib.IMAP4.error) as e:
        e = e if isinstance(e, ErrorIMAP) else ErrorIMAP("red", host)   # timeout o caída antes de poder entrar
        log.info("imap: cliente %s no conectado: %s", int(cid), e.codigo)
        return {"ok": False, "error": e.mensaje()}
    finally:
        if propia: con.close()
    try:
        from core.pipeline import sincronizar_ahora
        sincronizar_ahora(int(cid), forzar=True)   # primera búsqueda nada más conectar
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True}


def guardar_cuenta(con, cid: int, correo: str, host: str, puerto: int, secreto: str, tipo: str = "imap") -> None:
    """Guarda (o sustituye) el correo conectado del cliente con su secreto cifrado (Fernet, TOKEN_ENC_KEY): la contraseña de
    aplicación (tipo 'imap') o el refresh token de Microsoft (tipo 'microsoft'). Reconectar la misma cuenta conserva el
    progreso por carpeta y la ventana inicial; otra cuenta empieza de cero."""
    from core.google_oauth import cifrar
    prev = con.execute("SELECT correo, host, desde, tipo FROM imap_cuentas WHERE cliente_id=?", (int(cid),)).fetchone()
    misma = bool(prev and prev[0] == correo and prev[1] == host and (prev[3] or "imap") == tipo)
    if not misma: con.execute("DELETE FROM imap_carpetas WHERE cliente_id=?", (int(cid),))
    con.execute("DELETE FROM imap_cuentas WHERE cliente_id=?", (int(cid),))
    con.execute("""INSERT INTO imap_cuentas (cliente_id, correo, host, puerto, clave_enc, estado, fallos, desde, updated_at, tipo)
                   VALUES (?,?,?,?,?,'conectado',0,?,?,?)""",
                (int(cid), correo, host, int(puerto), cifrar(secreto), prev[2] if misma else inicio_backfill(date.today()).isoformat(),
                 _ahora(), tipo))
    con.commit()


def estado(cid: int) -> dict | None:
    """Para la UI: {'correo', 'host', 'tipo': 'imap'|'microsoft', 'estado': 'conectado'|'desconectado', 'error', 'ultima'}
    o None. Nunca la contraseña ni el token."""
    from core.pipeline import db
    con = db()
    try:
        r = con.execute("SELECT correo, host, tipo, estado, error, ultima FROM imap_cuentas WHERE cliente_id=?", (int(cid),)).fetchone()
        return dict(zip(("correo", "host", "tipo", "estado", "error", "ultima"), r)) if r else None
    finally: con.close()


def desconectar(cid: int) -> bool:
    """Borra al momento la contraseña cifrada y el progreso por carpeta. True si había una cuenta."""
    from core.pipeline import db
    con = db()
    try:
        hay = con.execute("SELECT 1 FROM imap_cuentas WHERE cliente_id=?", (int(cid),)).fetchone() is not None
        con.execute("DELETE FROM imap_carpetas WHERE cliente_id=?", (int(cid),))
        con.execute("DELETE FROM imap_cuentas WHERE cliente_id=?", (int(cid),)); con.commit()
        return hay
    finally: con.close()


def cuentas(con, solo: int | None = None) -> list[int]:
    """Clientes con el correo IMAP conectado (los 'desconectado' esperan a que el usuario vuelva a conectar)."""
    try:
        q = "SELECT cliente_id FROM imap_cuentas WHERE estado='conectado'" + ("" if config.ms_oauth_enabled() else " AND tipo<>'microsoft'")
        filas = con.execute(q + " AND cliente_id=?", (int(solo),)).fetchall() if solo else con.execute(q).fetchall()
        return [int(r[0]) for r in filas]
    except Exception:  # noqa: BLE001  (BD sin la tabla todavía)
        try: con.rollback()
        except Exception: pass  # noqa: BLE001
        return []


GRATIS_CADA_SEG = 7 * 86400   # plan Gratis: el correo IMAP se lee como mucho una vez cada 7 días


def toca_auto(con, cid: int) -> bool:
    """¿Lee la pasada automática de cada hora el correo IMAP de esta cuenta? Pro (y la prueba) siempre. Gratis: un escaneo
    por semana en total, contando «Escanear ahora» (uso.escaneos de la semana) y solo si la última lectura tiene 7 días o
    más. Si toca, la pasada gasta el escaneo de la semana."""
    from core import uso
    from core.google_oauth import es_pro
    if es_pro(con, cid): return True
    if uso.leer(con, cid, uso.semana())["escaneos"] >= uso.ESCANEOS_SEMANA_FREE: return False
    r = con.execute("SELECT ultima FROM imap_cuentas WHERE cliente_id=?", (int(cid),)).fetchone()
    if r and r[0]:
        try:
            if (datetime.now(timezone.utc) - datetime.fromisoformat(str(r[0]))).total_seconds() < GRATIS_CADA_SEG: return False
        except ValueError: pass
    uso.sumar(con, cid, uso.semana(), escaneos=1)
    return True


# ---------- escaneo ----------
def _fecha(d: date) -> str:
    return f"{d.day:02d}-{_MESES[d.month - 1]}-{d.year}"   # SINCE 01-Jan-2026 (en inglés, sin depender del locale)


def _uidvalidity(m) -> int:
    _, d = m.response("UIDVALIDITY")
    try: return int((d or [b"0"])[-1])
    except (TypeError, ValueError): return 0


def _marcar_carpeta(con, cid: int, carpeta: str, uv: int, ultimo: int) -> None:
    con.execute("""INSERT INTO imap_carpetas (cliente_id, carpeta, uidvalidity, ultimo_uid) VALUES (?,?,?,?)
                   ON CONFLICT (cliente_id, carpeta) DO UPDATE SET uidvalidity=excluded.uidvalidity, ultimo_uid=excluded.ultimo_uid""",
                (int(cid), carpeta, int(uv), int(ultimo)))
    con.commit()


def _con_adjuntos(m, uids: list[int]) -> set[int]:
    """De un lote, los correos que pueden llevar adjuntos (por su Content-Type) y no son enormes. Solo cabeceras."""
    typ, data = m.uid("FETCH", ",".join(map(str, uids)), "(UID RFC822.SIZE BODY.PEEK[HEADER.FIELDS (CONTENT-TYPE)])")
    out, data = set(), list(data or []) if typ == "OK" else []
    for i, d in enumerate(data):
        if not isinstance(d, tuple): continue
        meta = d[0] + (data[i + 1] if i + 1 < len(data) and isinstance(data[i + 1], bytes) else b"")   # el UID puede ir tras el literal
        u, s = re.search(rb"\bUID (\d+)", meta), re.search(rb"RFC822\.SIZE (\d+)", meta)
        if not u or (s and int(s.group(1)) > MAX_CORREO_BYTES): continue
        if email.message_from_bytes(d[1] or b"", policy=policy.default).get_content_type() not in _SOLO_TEXTO:
            out.add(int(u.group(1)))
    return out


def _guardar_adjuntos(con, cid: int, m, uid: int) -> int:
    """Baja el correo (BODY.PEEK[]: no lo marca como leído) y deja en storage sus adjuntos que pueden ser facturas."""
    from core import storage
    from core.formatos import ACEPTADOS
    from core.inbound_email import MAX_ADJUNTOS
    from integrations.google_sync import MAX_BYTES, nombre_seguro
    typ, data = m.uid("FETCH", str(uid), "(BODY.PEEK[])")
    raw = next((d[1] for d in data or [] if isinstance(d, tuple)), None) if typ == "OK" else None
    if not raw: return 0
    msg = email.message_from_bytes(raw, policy=policy.default)
    de, asunto = str(msg.get("From") or ""), str(msg.get("Subject") or "")
    n = vistos = 0
    for parte in msg.walk():
        if parte.is_multipart() or not parte.get_filename(): continue
        vistos += 1
        if vistos > MAX_ADJUNTOS: break
        nombre = nombre_seguro(parte.get_filename())
        if not nombre or not nombre.lower().endswith(ACEPTADOS): continue
        datos = parte.get_payload(decode=True) or b""
        if not datos or len(datos) > MAX_BYTES: continue
        from core.prefiltro import inline_basura
        if inline_basura(parte, nombre, datos): continue   # logo o firma incrustados en el cuerpo: ni se guarda
        try:
            from integrations.google_sync import _salto_correo
            from core.correo_filtro import direccion
            from core.no_detectadas import registrar_descartado
            salta = _salto_correo(cid, de, asunto, nombre, "imap")
        except Exception:  # noqa: BLE001
            salta = None
        if salta:
            try: registrar_descartado(cid, "email", nombre, salta[1], salta[0], data=datos, remitente=direccion(de))
            except Exception:  # noqa: BLE001
                pass
            continue   # sin guardar y sin IA
        h = hashlib.sha256(datos).hexdigest()
        if con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (file_hash=? OR hash=?)", (int(cid), h, h)).fetchone(): continue
        try:
            from core import ia_documentos
            if ia_documentos.ya_descartado(con, cid, h): continue   # el mismo archivo ya se descartó: sin IA
        except Exception:  # noqa: BLE001
            pass
        k = f"sync/{int(cid)}/imap_{h[:8]}_{nombre}"
        if storage.existe(k) or storage.descartado(k): continue
        storage.guardar(k, datos); storage.soltar(k)
        try:
            from core import ia_documentos
            from core.correo_filtro import direccion
            ia_documentos.recordar_fichero(cid, f"imap_{h[:8]}_{nombre}", direccion(de), con)
        except Exception:  # noqa: BLE001
            pass
        n += 1
    return n


def _escanear(con, cid: int, m, carpeta: str, desde: date, gmail: bool, fin: float) -> int:
    """Correos nuevos de una carpeta (UID > el último visto, o todo desde 'desde' si cambió UIDVALIDITY). Adjuntos guardados."""
    if m.select(_q(carpeta))[0] != "OK": return 0
    uv = _uidvalidity(m)
    r = con.execute("SELECT uidvalidity, ultimo_uid FROM imap_carpetas WHERE cliente_id=? AND carpeta=?", (int(cid), carpeta)).fetchone()
    ultimo = int(r[1] or 0) if r and r[0] is not None and int(r[0]) == uv else 0   # UIDVALIDITY nueva: los UID ya no valen
    crit = ["UID", f"{ultimo + 1}:*", "SINCE", _fecha(desde)] + (["X-GM-RAW", '"has:attachment"'] if gmail else [])
    typ, data = m.uid("SEARCH", *crit)
    uids = sorted(u for u in (int(x) for x in (data[0] or b"").split()) if u > ultimo) if typ == "OK" and data else []   # «n:*» devuelve el último aunque sea viejo
    nuevos = bajados = 0
    for i in range(0, len(uids), LOTE):
        if time.monotonic() > fin or bajados >= MAX_CORREOS: break
        lote = uids[i:i + LOTE]
        cand = _con_adjuntos(m, lote)
        for uid in lote:
            if time.monotonic() > fin or bajados >= MAX_CORREOS: break
            if uid in cand:
                nuevos += _guardar_adjuntos(con, cid, m, uid); bajados += 1
            ultimo = uid
        _marcar_carpeta(con, cid, carpeta, uv, ultimo)
    if not uids: _marcar_carpeta(con, cid, carpeta, uv, ultimo)
    return nuevos


def _fallo(con, cid: int, codigo: str, login: bool) -> int:
    """Guarda el error; los inicios de sesión rechazados cuentan y a los FALLOS_MAX seguidos la cuenta queda 'desconectado'."""
    if login:
        con.execute("""UPDATE imap_cuentas SET fallos=fallos+1, error=?,
                       estado=CASE WHEN fallos+1>=? THEN 'desconectado' ELSE estado END WHERE cliente_id=?""", (codigo, FALLOS_MAX, int(cid)))
    else:
        con.execute("UPDATE imap_cuentas SET error=? WHERE cliente_id=?", (codigo, int(cid)))
    con.commit()
    r = con.execute("SELECT fallos FROM imap_cuentas WHERE cliente_id=?", (int(cid),)).fetchone()
    return int(r[0]) if r else 0


def sincronizar_cliente(con, cid: int, log=print) -> dict:
    """Escanea Recibidos y Enviados del correo IMAP del cliente. Nunca lanza: {'estado': 'ok'|'auth'|'desconectado'|'error'|
    'sin_cuenta', 'nuevos': n, 'error': código}. Un servidor caído o lento solo afecta a esta cuenta."""
    from core.google_oauth import descifrar
    from core.pipeline import marcar_sync
    r = con.execute("SELECT correo, host, puerto, clave_enc, desde, tipo FROM imap_cuentas WHERE cliente_id=? AND estado='conectado'",
                    (int(cid),)).fetchone()
    if not r: return {"estado": "sin_cuenta", "nuevos": 0, "error": None}
    correo, host, puerto, enc, desde, tipo = r
    if tipo == "microsoft":
        if not config.ms_oauth_enabled(): return {"estado": "sin_cuenta", "nuevos": 0, "error": None}   # MS_OAUTH_ENABLED apagado
        from core import ms_mail
        return ms_mail.sincronizar_cliente(con, cid, enc, desde, log=log)
    try: clave = descifrar(enc)
    except Exception:  # noqa: BLE001  (TOKEN_ENC_KEY cambiada o perdida: hay que volver a conectar)
        con.execute("UPDATE imap_cuentas SET estado='desconectado', error='clave' WHERE cliente_id=?", (int(cid),)); con.commit()
        log("imap cliente", cid, "-> contraseña ilegible: desconectado")
        return {"estado": "desconectado", "nuevos": 0, "error": "clave"}
    fin, m = time.monotonic() + MAX_SEG, None
    try:
        m = _SoloLectura(_abrir(host, puerto))
        try: _entrar(m, correo, clave, host)
        except ErrorIMAP as e:
            n = _fallo(con, cid, e.codigo, login=True)
            log("imap cliente", cid, "-> inicio de sesión rechazado:", e.codigo, f"({n}/{FALLOS_MAX})")
            return {"estado": "desconectado" if n >= FALLOS_MAX else "auth", "nuevos": 0, "error": e.codigo}
        con.execute("UPDATE imap_cuentas SET fallos=0, error=NULL WHERE cliente_id=?", (int(cid),)); con.commit()
        d = date.fromisoformat(str(desde)[:10])
        nuevos = sum(_escanear(con, cid, m, c, d, host == "imap.gmail.com", fin) for c in carpetas(m))
        con.execute("UPDATE imap_cuentas SET ultima=? WHERE cliente_id=?", (_ahora(), int(cid))); con.commit()
        marcar_sync(con, cid, "imap")
        log("imap cliente", cid, "->", nuevos, "adjuntos nuevos")
        return {"estado": "ok", "nuevos": nuevos, "error": None}
    except Exception as e:  # noqa: BLE001  (ErrorIMAP de red, timeouts, respuestas raras del servidor)
        codigo = e.codigo if isinstance(e, ErrorIMAP) else type(e).__name__
        try:
            con.rollback(); _fallo(con, cid, codigo, login=False)
        except Exception: pass  # noqa: BLE001
        log("imap cliente", cid, "-> ERROR", codigo)
        return {"estado": "error", "nuevos": 0, "error": codigo}
    finally:
        if m: m.logout()
