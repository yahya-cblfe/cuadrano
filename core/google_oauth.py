"""OAuth web de Google (Gmail/Drive) para Cloud Run, con tokens por cliente cifrados en la BD.

GOOGLE_AUTH_MODE=desktop (por defecto): flujo local de siempre (credentials.json + token*.json), ver google_sync.login.
GOOGLE_AUTH_MODE=web: flujo con redirección a OAUTH_REDIRECT_URI. El cliente OAuth ("Web application") se lee de
GOOGLE_OAUTH_CLIENT_JSON (contenido JSON, p.ej. desde Secret Manager) o GOOGLE_OAUTH_CLIENT_FILE (ruta montada).
Los tokens se guardan en la tabla google_tokens cifrados con Fernet (TOKEN_ENC_KEY).

GOOGLE_SYNC_ENABLED apagado: no se construye ningún flujo ni se pide ningún scope (config.google_scopes() vacío).
Encendido, solo caben config.google_sync_limit() plazas de Gmail/Drive (tabla plazas_google): se anota la primera vez
que el OAuth termina bien y no se libera al desconectar ni al borrar la cuenta. Quien nunca conecta no gasta plaza.
El precio de fundador (billing.plazas_restantes) es otro cupo de 100: quien ya activó ese precio no se queda sin plaza.

CSRF: el parámetro state es un token Fernet (cifrado + firmado, caduca a los 10 min) con el cliente, un nonce y el
code_verifier PKCE, así sobrevive a la redirección aunque Streamlit pierda la sesión."""
import json
import secrets
from datetime import datetime, timezone

import config

STATE_TTL = 600


def _fernet():
    from cryptography.fernet import Fernet
    k = config.token_enc_key()
    if not k: raise RuntimeError("Falta TOKEN_ENC_KEY (Fernet.generate_key())")
    return Fernet(k.encode() if isinstance(k, str) else k)


def cifrar(texto: str) -> str:
    return _fernet().encrypt(texto.encode()).decode()


def descifrar(token: str, ttl: int | None = None) -> str:
    return _fernet().decrypt(token.encode(), ttl=ttl).decode()


def _client_config() -> dict:
    cfg = config.google_oauth_client()
    if not cfg: raise RuntimeError("Falta GOOGLE_OAUTH_CLIENT_JSON o GOOGLE_OAUTH_CLIENT_FILE")
    if "web" not in cfg: raise RuntimeError("El cliente OAuth debe ser de tipo 'Web application'")
    return cfg


def _flow(state=None, code_verifier=None, redirect_uri=None):
    scopes = config.google_scopes()
    if not scopes: raise RuntimeError("Gmail/Drive desactivado (GOOGLE_SYNC_ENABLED)")
    from google_auth_oauthlib.flow import Flow
    uri = redirect_uri or config.oauth_redirect_uri()   # la API v1 vuelve a su propio /sources/google/callback
    if not uri: raise RuntimeError("Falta OAUTH_REDIRECT_URI")
    return Flow.from_client_config(_client_config(), scopes=scopes, state=state,
                                   redirect_uri=uri, code_verifier=code_verifier,
                                   autogenerate_code_verifier=False)


def _states(con):
    con.execute("CREATE TABLE IF NOT EXISTS oauth_states (state TEXT PRIMARY KEY, cliente_id INTEGER NOT NULL, verifier TEXT NOT NULL, creado REAL NOT NULL)")
    return con


def tabla_plazas(con) -> None:
    """plazas_google: una fila por NIF (o por cuenta, si aún no hay NIF) la primera vez que conecta Google.
    No se borra al desconectar ni al eliminar la cuenta: el permiso de Google tampoco vuelve."""
    from core import esquema
    if esquema.LISTO: return
    con.execute("""CREATE TABLE IF NOT EXISTS plazas_google (
        clave TEXT PRIMARY KEY, cliente_id INTEGER, fecha REAL NOT NULL)""")


def ocupar_plaza(con, cid: int) -> None:
    """Anota la plaza de Gmail/Drive de esta cuenta. Idempotente. La demo no ocupa. No libera nada."""
    from core.pipeline import es_demo
    try:
        if es_demo(con, cid): return
    except Exception:  # noqa: BLE001
        return
    tabla_plazas(con)
    from core import uso
    import time
    k = uso.clave(con, cid)
    if not k: return
    if con.execute("SELECT 1 FROM plazas_google WHERE clave=?", (k,)).fetchone(): return
    con.execute("INSERT INTO plazas_google (clave, cliente_id, fecha) VALUES (?,?,?) ON CONFLICT (clave) DO NOTHING",
                (k, int(cid), time.time()))
    con.commit()


def heredar_tokens(con) -> None:
    """Quien ya tenía un token de Google ya gastó un permiso: esa plaza queda anotada (arranque). Idempotente."""
    tabla_plazas(con)
    try:
        if not list(con.execute("PRAGMA table_info(google_tokens)")): return
        ids = [r[0] for r in con.execute("SELECT cliente_id FROM google_tokens").fetchall()]
    except Exception:  # noqa: BLE001
        return
    for cid in ids:
        if cid: ocupar_plaza(con, int(cid))


def _fundador_google(con, cid: int) -> bool:
    """True si esta cuenta activó alguna vez el precio fundador (tier early). Se le prometió Gmail/Drive:
    no se le niega la plaza aunque plazas_google ya esté en el tope. Es otro 100 que billing.plazas_restantes."""
    try:
        cols = [r[1] for r in con.execute("PRAGMA table_info(subscriptions)")]
    except Exception:  # noqa: BLE001
        return False
    if "tier" not in cols or "activated_at" not in cols: return False
    return con.execute("""SELECT 1 FROM subscriptions s JOIN usuarios u ON u.id=s.usuario_id
        WHERE u.cliente_id=? AND s.tier='early' AND s.activated_at IS NOT NULL LIMIT 1""", (int(cid),)).fetchone() is not None


def plaza(con, cid: int) -> bool:
    """¿Puede conectar Gmail/Drive? Ya tiene plaza, o quedan menos de config.google_sync_limit() anotadas,
    o es fundador (early ya activado). Sin tabla de usuarios (uso local) no hay a quién contar: sí.
    Una cuenta que nunca conecta no anota fila. La demo puede, y no ocupa."""
    if not list(con.execute("PRAGMA table_info(usuarios)")): return True
    r = con.execute("SELECT MIN(id) FROM usuarios WHERE cliente_id=?", (int(cid),)).fetchone()
    if not r or r[0] is None: return False
    from core.pipeline import es_demo
    try:
        if es_demo(con, cid): return True
    except Exception:  # noqa: BLE001
        pass
    tabla_plazas(con)
    from core import uso
    k = uso.clave(con, cid)
    if k and con.execute("SELECT 1 FROM plazas_google WHERE clave=?", (k,)).fetchone(): return True
    if _fundador_google(con, cid): return True
    n = con.execute("SELECT COUNT(*) FROM plazas_google").fetchone()[0]
    return int(n or 0) < config.google_sync_limit()


PLANES_GOOGLE = ("pro", "premium", "business")   # Gmail/Drive es del plan Pro; el plan Gratis conecta su correo por IMAP
HORA_DEF = 7   # escaneo diario por defecto a las 7:00 (Europe/Madrid)


def es_pro(con, cid: int) -> bool:
    """¿Tiene la cuenta el plan Pro (o Premium)? Sin tabla de usuarios (uso local) no hay planes: sí."""
    if not list(con.execute("PRAGMA table_info(usuarios)")): return True
    from core import uso
    if uso.en_prueba(con, cid): return True   # prueba de Pro de 14 días por NIF
    return con.execute(f"SELECT 1 FROM usuarios WHERE cliente_id=? AND LOWER(COALESCE(plan,'free')) IN ({','.join('?' * len(PLANES_GOOGLE))})",
                       (int(cid), *PLANES_GOOGLE)).fetchone() is not None


def puede_conectar(con, cid: int) -> bool:
    """Gmail/Drive encendido, plan Pro y la cuenta ya conectada o con plaza."""
    if not config.google_sync_enabled() or not es_pro(con, cid): return False
    if con.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone(): return True
    return plaza(con, cid)


def programa(con, cid: int) -> tuple[bool, int]:
    """(escaneo diario activo, hora 0-23 en Europe/Madrid) del cliente."""
    activo, hora, _ = programa_hm(con, cid)
    return activo, hora


def programa_hm(con, cid: int) -> tuple[bool, int, int]:
    """(escaneo diario activo, hora 0-23, minuto 0/15/30/45) en Europe/Madrid."""
    r = con.execute("SELECT google_scan_activo, google_scan_hora, google_scan_minuto FROM clientes WHERE id=?", (int(cid),)).fetchone()
    if not r: return True, HORA_DEF, 0
    return (r[0] is None or bool(r[0]), HORA_DEF if r[1] is None else int(r[1]) % 24, 0 if r[2] is None else (int(r[2]) % 60) // 15 * 15)


MAX_HORAS = 4   # escaneos automáticos al día como mucho


def normalizar_horas(valores) -> list[tuple[int, int]]:
    """[«07:00», «19:30», (8, 5)…] -> horas válidas (0-23) con minutos de 15 en 15, sin repetir, ordenadas; como mucho MAX_HORAS.
    ValueError si alguna no es una hora."""
    out = set()
    for v in valores or []:
        if isinstance(v, (list, tuple)) and len(v) == 2: h, m = int(v[0]), int(v[1])
        else:
            partes = str(v).strip().split(":")
            if len(partes) != 2 or not all(x.strip().isdigit() for x in partes): raise ValueError(str(v))
            h, m = int(partes[0]), int(partes[1])
        if not (0 <= h <= 23 and 0 <= m <= 59): raise ValueError(str(v))
        out.add((h, m // 15 * 15))
    return sorted(out)[:MAX_HORAS]


def horarios(con, cid: int) -> list[tuple[int, int]]:
    """Horas del escaneo automático del día (Europe/Madrid): las de google_scan_horas o, si no hay, la hora:minuto de siempre."""
    activo, hora, minuto = programa_hm(con, cid)
    try:
        r = con.execute("SELECT google_scan_horas FROM clientes WHERE id=?", (int(cid),)).fetchone()
        lista = normalizar_horas(str(r[0]).split(",")) if r and r[0] else []
    except (ValueError, Exception):  # noqa: BLE001  (columna aún sin migrar o dato raro: la hora de siempre)
        lista = []
    return lista or [(hora, minuto)]


def toca_escanear(con, cid: int, manual: bool = False) -> bool:
    """¿Se escanea Gmail/Drive de esta cuenta ahora? Plan Pro y Google conectado; en el trabajo de cada hora, además, el
    escaneo diario activo, su hora (Europe/Madrid) y que hoy no se haya hecho ya. «Sincronizar ahora» (manual) no mira la hora."""
    if not con.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone() or not es_pro(con, cid): return False
    if manual: return True
    from zoneinfo import ZoneInfo
    activo = programa_hm(con, cid)[0]
    if not activo: return False
    madrid = ZoneInfo("Europe/Madrid")
    ahora = datetime.now(madrid)
    # la última de sus horas de hoy que ya pasó; toca si no se ha escaneado desde entonces (con el trabajo a en punto, 14:30
    # se hace a las 15:00; si una ejecución falla, la siguiente lo recupera; con varias horas, una vez por cada una)
    pasadas = [ahora.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in horarios(con, cid) if (h, m) <= (ahora.hour, ahora.minute)]
    if not pasadas: return False
    r = con.execute("SELECT last_sync_gmail FROM clientes WHERE id=?", (int(cid),)).fetchone()
    try: ultima = datetime.fromisoformat(str(r[0])).astimezone(madrid) if r and r[0] else None
    except ValueError: ultima = None
    return ultima is None or ultima < max(pasadas)


def disponible(cid: int) -> bool:
    """Para la UI: ¿puede esta cuenta usar Gmail/Drive? False con GOOGLE_SYNC_ENABLED apagado o sin plaza."""
    if not config.google_sync_enabled(): return False
    from core.pipeline import db
    con = db()
    try: return puede_conectar(con, cid)
    finally: con.close()


def url_autorizacion(cid: int, con=None, redirect_uri: str | None = None, navegador: str | None = None) -> str:
    """URL de consentimiento de Google. Solo debe llamarse desde una sesión iniciada: el state es aleatorio,
    se guarda en la BD ligado a ese cliente y sirve una sola vez durante STATE_TTL.
    RuntimeError con GOOGLE_SYNC_ENABLED apagado; PermissionError si la cuenta no tiene plaza."""
    import time
    from core.pipeline import db
    if not config.google_sync_enabled(): raise RuntimeError("Gmail/Drive desactivado (GOOGLE_SYNC_ENABLED)")
    propia = con is None
    con = _states(con or db())
    try:
        if not puede_conectar(con, cid): raise PermissionError("sin plaza para conectar Gmail/Drive")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        con.execute("DELETE FROM oauth_states WHERE creado<? OR (cliente_id=? AND state NOT LIKE 'ms.%')",   # los de Microsoft, no
                    (time.time() - STATE_TTL, int(cid)))
        con.execute("INSERT INTO oauth_states (state, cliente_id, verifier, creado) VALUES (?,?,?,?)",
                    (state, int(cid), verifier, time.time()))
        con.commit()
        from core import oauth_nav
        oauth_nav.vincular(con, state, navegador)   # la vuelta solo vale en este navegador
    finally:
        if propia: con.close()
    url, _ = _flow(state=state, code_verifier=verifier, redirect_uri=redirect_uri).authorization_url(access_type="offline", prompt="consent")
    return url


def leer_state(con, state: str) -> dict:
    """Consume el state (un solo uso). ValueError si no existe o caducó."""
    import time
    _states(con)
    r = con.execute("SELECT cliente_id, verifier, creado FROM oauth_states WHERE state=?", (state or "",)).fetchone()
    if not r: raise ValueError("state OAuth inválido o ya usado")
    con.execute("DELETE FROM oauth_states WHERE state=?", (state,)); con.commit()
    if time.time() - r[2] > STATE_TTL: raise ValueError("state OAuth caducado")
    return {"cid": int(r[0]), "v": r[1]}


def callback(con, code: str, state: str, cid_sesion: int | None = None, redirect_uri: str | None = None, navegador: str | None = None) -> int:
    """Intercambia el code por tokens y los guarda cifrados. Devuelve el cliente_id. redirect_uri: la misma que en
    url_autorizacion (por defecto OAUTH_REDIRECT_URI). Exige la sesión iniciada del mismo cliente que pidió el state y el
    mismo navegador (cookie cq_oauth): si no, cualquiera podría enlazar su Gmail a una cuenta ajena con un enlace preparado."""
    if not config.google_sync_enabled(): raise RuntimeError("Gmail/Drive desactivado (GOOGLE_SYNC_ENABLED)")
    d = leer_state(con, state)
    if cid_sesion is None: raise PermissionError("hay que iniciar sesión para conectar Gmail/Drive")
    if int(cid_sesion) != d["cid"]:
        raise ValueError("state OAuth de otro cliente")
    if not puede_conectar(con, d["cid"]): raise PermissionError("sin plaza para conectar Gmail/Drive")
    from core import oauth_nav
    if not oauth_nav.comprobar(con, state, navegador): raise ValueError("state OAuth de otro navegador")
    fl = _flow(state=state, code_verifier=d["v"], redirect_uri=redirect_uri)
    fl.fetch_token(code=code)
    guardar(con, d["cid"], fl.credentials, email=_email_google(fl.credentials))
    ocupar_plaza(con, d["cid"])   # la plaza se gasta al conectar, no al darse de alta; no se libera después
    from core.pipeline import olvidar_sync_gmail
    olvidar_sync_gmail(con, d["cid"])   # cuenta (quizá distinta): la primera sincronización recorre toda la ventana
    try:
        from core.pipeline import sincronizar_ahora
        sincronizar_ahora(d["cid"], forzar=True)   # primera sincronización nada más enlazar
    except Exception:
        pass
    return d["cid"]


def _email_google(creds) -> str | None:
    """Cuenta de Google enlazada (Gmail getProfile, permitido con gmail.readonly)."""
    try:
        from googleapiclient.discovery import build
        return build("gmail", "v1", credentials=creds, cache_discovery=False).users().getProfile(userId="me").execute().get("emailAddress")
    except Exception:
        return None


def email_enlazado(cid: int) -> str | None:
    """Para la UI: correo de la cuenta de Google enlazada, o None."""
    from core.pipeline import db
    con = db()
    try:
        r = con.execute("SELECT email FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone()
        return r[0] if r else None
    finally: con.close()


def conectado(cid: int) -> bool:
    """Para la UI: ¿hay un token de Google guardado para este cliente?"""
    from core.pipeline import db
    con = db()
    try:
        return con.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone() is not None
    finally: con.close()


def desconectar(cid: int) -> bool:
    """Revoca el acceso en Google (si responde) y borra el token del cliente. True si había uno."""
    from core.pipeline import db
    con = db()
    try:
        r = con.execute("SELECT token_enc FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone()
        if not r: return False
        try:
            info = json.loads(descifrar(r[0]))
            tok = info.get("refresh_token") or info.get("token")
            if tok:
                import requests   # token en el cuerpo, no en la URL (no queda en logs)
                requests.post("https://oauth2.googleapis.com/revoke", data={"token": tok}, timeout=10)
        except Exception:
            pass   # aunque Google no responda, aquí el token se borra igualmente
        con.execute("DELETE FROM google_tokens WHERE cliente_id=?", (int(cid),)); con.commit()
        from core.pipeline import olvidar_sync_gmail
        olvidar_sync_gmail(con, cid)
        return True
    finally: con.close()


def guardar(con, cid: int, creds, email: str | None = None) -> None:
    from core.pipeline import es_demo
    if es_demo(con, cid): return   # demo: solo lectura
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con.execute("""INSERT INTO google_tokens (cliente_id, token_enc, updated_at) VALUES (?,?,?)
                   ON CONFLICT (cliente_id) DO UPDATE SET token_enc=excluded.token_enc, updated_at=excluded.updated_at""",
                (int(cid), cifrar(creds.to_json()), ts))
    if email: con.execute("UPDATE google_tokens SET email=? WHERE cliente_id=?", (email, int(cid)))
    con.commit()


def cargar(con, cid: int):
    """Credentials del cliente desde la BD (refresca y re-guarda si ha caducado). None si no ha conectado Google."""
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    r = con.execute("SELECT token_enc FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone()
    if not r: return None
    creds = Credentials.from_authorized_user_info(json.loads(descifrar(r[0])))
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        guardar(con, cid, creds)
    return creds
