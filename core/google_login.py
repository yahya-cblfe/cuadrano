"""«Iniciar sesión con Google»: OpenID Connect con el mismo cliente OAuth web de la app (GOOGLE_OAUTH_CLIENT_JSON) y la
misma OAUTH_REDIRECT_URI, pidiendo solo openid, email y profile. No da acceso a Gmail ni a Drive (eso es core.google_oauth,
aparte, opcional y tras GOOGLE_SYNC_ENABLED); se apaga con GOOGLE_LOGIN_ENABLED=off.

Código + PKCE + nonce; state de un solo uso ('gl.' + token) en google_login_states, que guarda también el idioma.
El id_token llega directamente del endpoint de tokens de Google por HTTPS con el secreto del cliente (OIDC Core 3.1.3.7)
y se comprueban iss, aud, exp, nonce y email_verified. Una cuenta que ya existe se enlaza por correo solo si Google es la
autoridad de ese correo (Gmail o Google Workspace, claim hd); si no, hay que entrar con la contraseña.
Códigos, tokens y el secreto del cliente nunca se escriben en logs."""
import base64, hashlib, json, logging, secrets, time
from urllib.parse import urlencode

import config

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
SCOPES = ("openid", "email", "profile")
EMISORES = ("https://accounts.google.com", "accounts.google.com")
PREFIJO = "gl."
STATE_TTL = 600
TIMEOUT = 20
log = logging.getLogger("google_login")


def _cliente() -> dict | None:
    """El cliente OAuth propio del login (GOOGLE_LOGIN_CLIENT_JSON); si no hay, el de Gmail/Drive (GOOGLE_OAUTH_CLIENT_JSON)."""
    try:
        w = (config.google_login_client() or config.google_oauth_client() or {}).get("web") or {}
    except Exception:  # noqa: BLE001  (JSON mal formado: como si no hubiera cliente)
        return None
    return w if w.get("client_id") and w.get("client_secret") else None


def disponible() -> bool:
    """¿Se ofrece el botón? GOOGLE_LOGIN_ENABLED, un cliente OAuth web y la URI de vuelta."""
    return bool(config.google_login_enabled() and _cliente() and config.oauth_redirect_uri())


_STATES_OK = False


def _states(con):
    from core import esquema
    from core.db import add_col
    if esquema.LISTO and _STATES_OK: return con   # ya hecho al arrancar (core.esquema)
    con.execute("CREATE TABLE IF NOT EXISTS google_login_states (state TEXT PRIMARY KEY, verifier TEXT NOT NULL, nonce TEXT NOT NULL, "
                "lang TEXT, creado REAL NOT NULL)")
    add_col(con, "google_login_states", "redirect", "TEXT")   # API v1: su propio /auth/google/callback
    add_col(con, "google_login_states", "siguiente", "TEXT")  # API v1: a qué página de la app volver
    add_col(con, "google_login_states", "plan", "TEXT")
    add_col(con, "google_login_states", "acepta_terminos", "INTEGER")
    globals()["_STATES_OK"] = True   # API v1: casilla marcada antes de ir a Google (altas nuevas)       # ?plan= del registro (pro/founder/free): solo lleva al pago, no da Pro
    return con


def url(lang: str = "es", con=None, redirect_uri: str | None = None, siguiente: str | None = None, plan: str | None = None,
        acepta_terminos: bool = False, navegador: str | None = None) -> str:
    """URL de Google para entrar o crear la cuenta. redirect_uri: por defecto OAUTH_REDIRECT_URI (la app Streamlit);
    siguiente: ruta de la app a la que volver (API v1). navegador: valor de la cookie cq_oauth (core.oauth_nav); sin él
    la vuelta se rechaza (login CSRF). RuntimeError si no está disponible."""
    from core.pipeline import db
    if not disponible(): raise RuntimeError("Iniciar sesión con Google no está configurado")
    state, verifier, nonce = PREFIJO + secrets.token_urlsafe(32), secrets.token_urlsafe(64), secrets.token_urlsafe(24)
    redirect = redirect_uri or config.oauth_redirect_uri()
    propia = con is None
    con = _states(con or db())
    try:
        con.execute("DELETE FROM google_login_states WHERE creado<?", (time.time() - STATE_TTL,))
        con.execute("INSERT INTO google_login_states (state, verifier, nonce, lang, creado, redirect, siguiente, plan, acepta_terminos) VALUES (?,?,?,?,?,?,?,?,?)",
                    (state, verifier, nonce, "en" if lang == "en" else "es", time.time(), redirect, siguiente,
                     plan if plan in ("pro", "founder", "free") else None, 1 if acepta_terminos else 0))
        con.commit()
        from core import oauth_nav
        oauth_nav.vincular(con, state, navegador)
    finally:
        if propia: con.close()
    reto = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = {"client_id": _cliente()["client_id"], "redirect_uri": redirect, "response_type": "code",
         "scope": " ".join(SCOPES), "state": state, "nonce": nonce, "code_challenge": reto, "code_challenge_method": "S256",
         "prompt": "select_account", "hl": "en" if lang == "en" else "es"}
    return f"{AUTH}?{urlencode(q)}"


def _leer_state(con, state: str) -> dict | None:
    """Consume el state (un solo uso). None si no existe, ya se usó o caducó."""
    _states(con)
    r = con.execute("SELECT verifier, nonce, lang, creado, redirect, siguiente, plan, acepta_terminos FROM google_login_states WHERE state=?", (state or "",)).fetchone()
    if not r: return None
    con.execute("DELETE FROM google_login_states WHERE state=?", (state,)); con.commit()
    return None if time.time() - r[3] > STATE_TTL else {"v": r[0], "nonce": r[1], "lang": r[2] or "es", "redirect": r[4], "siguiente": r[5], "plan": r[6], "acepta_terminos": bool(r[7])}


def _claims(id_token: str) -> dict:
    cuerpo = id_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))


def autoritativo(email: str, hd: str | None) -> bool:
    """¿Es Google la autoridad de este correo? Gmail, o un dominio de Google Workspace (claim hd del mismo dominio)."""
    dom = (email or "").rsplit("@", 1)[-1].lower()
    return dom in ("gmail.com", "googlemail.com") or bool(hd and hd.lower() == dom)


def completar(params: dict, db: str | None = None, navegador: str | None = None) -> dict:
    """Vuelta de Google (?code=&state=gl.… o ?error=…); db: la BD de usuarios (como core.datos.db_path()). Nunca lanza.
    Devuelve {'lang', 'user' (dict de auth.login) | 'nuevo' ({'email', 'sub', 'nombre'}: falta completar el alta) |
    'error' (mensaje en español)}."""
    import requests
    from core import auth
    from core.pipeline import db as bd
    from core import oauth_nav
    con = bd()
    try:
        st_ = _leer_state(con, params.get("state") or "")
        if st_ and not oauth_nav.comprobar(con, params.get("state") or "", navegador):   # otro navegador: login CSRF
            log.warning("google login: state de otro navegador"); st_ = None
    finally:
        con.close()
    if params.get("error"):
        return {"lang": (st_ or {}).get("lang", "es"), "error": "Has cancelado el inicio de sesión con Google."}
    if not st_ or not params.get("code"):
        return {"lang": "es", "error": "El enlace de Google ha caducado o no es válido. Vuelve a pulsar «Iniciar sesión con Google»."}
    fallo = {"lang": st_["lang"], "siguiente": st_.get("siguiente"), "plan": st_.get("plan"), "acepta_terminos": st_.get("acepta_terminos", False), "error": "No hemos podido iniciar sesión con Google. Vuelve a intentarlo."}
    cli = _cliente()
    if not cli: return fallo
    try:
        r = requests.post(TOKEN, data={"code": params["code"], "client_id": cli["client_id"], "client_secret": cli["client_secret"],
                                       "redirect_uri": st_.get("redirect") or config.oauth_redirect_uri(), "grant_type": "authorization_code",
                                       "code_verifier": st_["v"]}, timeout=TIMEOUT)
        c = _claims(r.json()["id_token"]) if r.status_code == 200 else None
    except Exception:  # noqa: BLE001  (red, JSON o id_token mal formado: sin detalles)
        c = None
    if not c:
        log.info("google login: intercambio de código rechazado"); return fallo
    if (c.get("iss") not in EMISORES or c.get("aud") != cli["client_id"] or float(c.get("exp") or 0) < time.time() - 60
            or not secrets.compare_digest(str(c.get("nonce") or ""), st_["nonce"]) or not c.get("sub")):
        log.warning("google login: id_token no válido"); return fallo
    email = str(c.get("email") or "").strip().lower()
    if not email or c.get("email_verified") not in (True, "true"):
        return {**fallo, "error": "Tu cuenta de Google no tiene un correo verificado."}
    try:
        user = auth.usuario_google(str(c["sub"]), email, autoritativo(email, c.get("hd")), db=db)
    except ValueError as e:
        return {**fallo, "error": str(e)}
    if user:
        log.info("google login: usuario %s", user["id"]); return {"lang": st_["lang"], "siguiente": st_.get("siguiente"), "plan": st_.get("plan"), "acepta_terminos": st_.get("acepta_terminos", False), "user": user}
    if auth.email_desechable(email):
        return {**fallo, "error": "Usa un correo real: no admitimos direcciones temporales."}
    return {"lang": st_["lang"], "siguiente": st_.get("siguiente"), "plan": st_.get("plan"), "acepta_terminos": st_.get("acepta_terminos", False),
            "nuevo": {"email": email, "sub": str(c["sub"]), "nombre": str(c.get("name") or "")[:80]}}
