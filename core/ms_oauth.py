"""DESACTIVADO por defecto (MS_OAUTH_ENABLED=off): Outlook, Hotmail y Live se conectan por IMAP con contraseña de aplicación.

«Conectar con Microsoft» para Outlook, Hotmail, Live y Microsoft 365: OAuth 2.0 (código + PKCE) contra
login.microsoftonline.com/common y Microsoft Graph con el permiso Mail.Read, de solo lectura. Sin contraseñas de
aplicación, que Microsoft ya no acepta por IMAP.

Env: MS_CLIENT_ID, MS_CLIENT_SECRET (Secret Manager) y MS_REDIRECT_URI (por defecto OAUTH_REDIRECT_URI, la misma que
Google). Sin cliente configurado, disponible() es False y la app no lo ofrece.
Se pide solo: openid + email (saber qué cuenta es), offline_access (seguir leyendo cada hora sin volver a pedir permiso)
y Mail.Read. Nada que permita escribir, enviar, mover ni borrar. El refresh token se guarda cifrado (Fernet,
TOKEN_ENC_KEY) en imap_cuentas con tipo 'microsoft'; el access token vive solo en memoria durante el escaneo.
CSRF: state aleatorio de un solo uso ('ms.' + token) en oauth_states, ligado al cliente, con el code_verifier PKCE.
Tokens, códigos y secretos nunca se escriben en logs ni vuelven a la UI."""
import base64, hashlib, json, logging, secrets, time
from urllib.parse import urlencode

import config

AUTORIDAD = "https://login.microsoftonline.com/common/oauth2/v2.0"
SCOPES = ("openid", "email", "offline_access", "https://graph.microsoft.com/Mail.Read")
PREFIJO = "ms."
HOST = "graph.microsoft.com"
TIMEOUT = 30
STATE_TTL = 600
log = logging.getLogger("ms_oauth")
_ADMIN = ("AADSTS65001", "AADSTS90094", "AADSTS90095", "consent_required", "admin")


class ErrorMS(Exception):
    """Error del inicio de sesión de Microsoft; codigo: 'credenciales' (token revocado o caducado) | 'red' | 'permiso'."""
    def __init__(self, codigo: str): super().__init__(codigo); self.codigo = codigo


def disponible() -> bool:
    """¿Se ofrece? MS_OAUTH_ENABLED encendido (por defecto no) y la aplicación de Microsoft configurada (MS_CLIENT_ID,
    MS_CLIENT_SECRET y la URI de vuelta). Apagado, nada de este módulo se usa ni se exige su configuración."""
    return bool(config.ms_oauth_enabled() and config.ms_client_id() and config.ms_client_secret() and config.ms_redirect_uri())


def _post(datos: dict) -> dict:
    """POST al endpoint de tokens (el secreto va en el cuerpo, nunca en la URL). ErrorMS sin detalles del servidor."""
    import requests
    try:
        r = requests.post(f"{AUTORIDAD}/token", data={"client_id": config.ms_client_id(), "client_secret": config.ms_client_secret(), **datos},
                          timeout=TIMEOUT)
    except requests.RequestException:
        raise ErrorMS("red") from None
    try: d = r.json()
    except ValueError: d = {}
    if r.status_code >= 500 or r.status_code == 429: raise ErrorMS("red")
    if r.status_code != 200 or "error" in d:
        err = f"{d.get('error', '')} {d.get('error_description', '')}"
        raise ErrorMS("permiso" if any(a.lower() in err.lower() for a in _ADMIN) else "credenciales")
    return d


def _correo(id_token: str | None) -> str | None:
    """Cuenta que ha dado permiso, del id_token (recibido directamente del endpoint de tokens por HTTPS)."""
    try:
        cuerpo = id_token.split(".")[1]
        c = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
    except Exception:  # noqa: BLE001
        return None
    if c.get("aud") != config.ms_client_id(): return None
    return (c.get("email") or c.get("preferred_username") or "").strip().lower() or None


def url_autorizacion(cid: int, con=None, navegador: str | None = None) -> str:
    """URL de consentimiento de Microsoft para este cliente (state de un solo uso, STATE_TTL). RuntimeError sin configurar;
    PermissionError en la demo."""
    from core.google_oauth import _states
    from core.pipeline import db, es_demo
    if not disponible(): raise RuntimeError("Microsoft sin configurar (MS_CLIENT_ID / MS_CLIENT_SECRET)")
    propia = con is None
    con = _states(con or db())
    try:
        if es_demo(con, cid): raise PermissionError("demo de solo lectura")
        state, verifier = PREFIJO + secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        con.execute("DELETE FROM oauth_states WHERE creado<? OR (cliente_id=? AND state LIKE 'ms.%')", (time.time() - STATE_TTL, int(cid)))
        con.execute("INSERT INTO oauth_states (state, cliente_id, verifier, creado) VALUES (?,?,?,?)", (state, int(cid), verifier, time.time()))
        con.commit()
        from core import oauth_nav
        oauth_nav.vincular(con, state, navegador)
    finally:
        if propia: con.close()
    reto = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {"client_id": config.ms_client_id(), "response_type": "code", "redirect_uri": config.ms_redirect_uri(), "response_mode": "query",
         "scope": " ".join(SCOPES), "state": state, "code_challenge": reto, "code_challenge_method": "S256", "prompt": "select_account"}
    return f"{AUTORIDAD}/authorize?{urlencode(q)}"


def callback(con, code: str, state: str, cid_sesion: int | None = None, navegador: str | None = None) -> int:
    """Cambia el código por tokens y guarda la cuenta (refresh token cifrado). Devuelve el cliente_id."""
    from core.google_oauth import leer_state
    from core.imap_sync import guardar_cuenta
    if not disponible(): raise RuntimeError("Microsoft desactivado (MS_OAUTH_ENABLED)")
    if not (state or "").startswith(PREFIJO): raise ValueError("state de otro proveedor")
    d = leer_state(con, state)
    if cid_sesion is None: raise PermissionError("hay que iniciar sesión para conectar Microsoft")
    if int(cid_sesion) != d["cid"]: raise ValueError("state de otro cliente")
    from core import oauth_nav
    if not oauth_nav.comprobar(con, state, navegador): raise ValueError("state de otro navegador")
    t = _post({"grant_type": "authorization_code", "code": code, "redirect_uri": config.ms_redirect_uri(),
               "code_verifier": d["v"], "scope": " ".join(SCOPES)})
    if "mail.read" not in str(t.get("scope", "")).lower() or not t.get("refresh_token"): raise ErrorMS("permiso")
    correo = _correo(t.get("id_token"))
    if not correo: raise ErrorMS("credenciales")
    guardar_cuenta(con, d["cid"], correo, HOST, 443, t["refresh_token"], tipo="microsoft")
    log.info("microsoft: cliente %s conectado", d["cid"])
    try:
        from core.pipeline import sincronizar_ahora
        sincronizar_ahora(d["cid"], forzar=True)   # primera búsqueda nada más conectar
    except Exception:  # noqa: BLE001
        pass
    return d["cid"]


def completar(params: dict, cid_sesion: int | None = None, navegador: str | None = None) -> tuple[bool, str]:
    """Vuelta de Microsoft a la app (?code=&state=ms.… o ?error=…): (ok, mensaje en español). Nunca lanza."""
    from core.db import connect, init_db
    if not disponible():
        return False, "La conexión con Microsoft no está disponible. Conecta Outlook por IMAP con una contraseña de aplicación."
    if params.get("error"):
        txt = f"{params.get('error', '')} {params.get('error_description', '')}"
        if params.get("error") == "access_denied" and not any(a.lower() in txt.lower() for a in _ADMIN):
            return False, "Has cancelado la conexión con Microsoft. Puedes volver a intentarlo cuando quieras desde Fuentes."
        if any(a.lower() in txt.lower() for a in _ADMIN):
            return False, ("Tu organización no deja conectar aplicaciones por tu cuenta: pide a tu administrador que apruebe Cuadrano "
                           "o usa el reenvío por email.")
        return False, "Microsoft no ha dado acceso. Vuelve a intentarlo desde Fuentes o usa el reenvío por email."
    con = init_db(connect())
    try:
        callback(con, params.get("code") or "", params.get("state") or "", cid_sesion, navegador)
        return True, "Outlook conectado. Ya estamos buscando tus facturas: puedes cerrar esta pestaña y volver a la app."
    except ErrorMS as e:
        log.info("microsoft: conexión rechazada: %s", e.codigo)
        if e.codigo == "permiso":
            return False, "Para leer tus facturas hace falta el permiso de leer el correo (solo lectura). Vuelve a conectar y acéptalo."
        return False, "No hemos podido completar la conexión con Microsoft. Vuelve a intentarlo desde Fuentes."
    except Exception as e:  # noqa: BLE001  (state caducado o de otro cliente: sin detalles)
        log.info("microsoft: callback falló: %s", type(e).__name__)
        return False, "El enlace de conexión ha caducado o no es válido. Vuelve a pulsar «Conectar con Microsoft» en Fuentes."
    finally:
        con.close()


def access_token(con, cid: int, enc: str) -> str:
    """Access token nuevo a partir del refresh token guardado; si Microsoft lo rota, se guarda el nuevo (cifrado).
    ErrorMS('credenciales') si el permiso se ha retirado o ha caducado."""
    from core.google_oauth import cifrar, descifrar
    t = _post({"grant_type": "refresh_token", "refresh_token": descifrar(enc), "scope": " ".join(SCOPES)})
    if not t.get("access_token"): raise ErrorMS("credenciales")
    if t.get("refresh_token"):
        con.execute("UPDATE imap_cuentas SET clave_enc=? WHERE cliente_id=?", (cifrar(t["refresh_token"]), int(cid))); con.commit()
    return t["access_token"]
