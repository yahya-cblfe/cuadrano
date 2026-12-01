"""Autenticación de usuarios (stdlib only)."""
import hashlib, hmac, os, re, sqlite3, shutil, tempfile
from datetime import datetime, timezone

import config
from core import db as _db
DB = config.DB_PATH   # raíz del proyecto
ITER = 600_000          # PBKDF2-SHA256 (OWASP 2023); hashes viejos (200k) se rehacen al entrar
ITER_LEGACY = 200_000   # usuarios sin pw_iter guardado

SCHEMA = """CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT,
    salt TEXT, cliente_id INTEGER REFERENCES clientes(id), created_at TEXT)"""

PLANES = ("free", "pro", "premium")
TIPOS = ("autonomo", "sociedad")

_INIT = set()

def init_db(db: str | None = None) -> None:
    """Crea/migra la tabla usuarios (idempotente). No borra ni recrea nada."""
    c = _db.connect(db or DB, timeout=30)
    try:
        c.execute(SCHEMA)
        cols = [r[1] for r in c.execute("PRAGMA table_info(usuarios)")]
        if "plan" not in cols: c.execute("ALTER TABLE usuarios ADD COLUMN plan TEXT DEFAULT 'free'")
        if "stripe_status" not in cols: c.execute("ALTER TABLE usuarios ADD COLUMN stripe_status TEXT")
        if "pw_iter" not in cols: c.execute("ALTER TABLE usuarios ADD COLUMN pw_iter INTEGER")   # NULL = ITER_LEGACY
        for col, typ in (("email_verificado", "INTEGER"),   # NULL = cuenta anterior a la verificación (se da por buena)
                         ("totp_secret", "TEXT"), ("totp_activo", "INTEGER DEFAULT 0"), ("totp_ultimo", "INTEGER"),
                         ("pref_tema", "TEXT"), ("pref_avisos_plazos", "INTEGER DEFAULT 1"), ("pref_resumen_semanal", "INTEGER DEFAULT 0"),
                         ("google_sub", "TEXT")):   # google_sub: cuenta de Google con la que entra («Iniciar sesión con Google»)
            if col not in cols: c.execute(f"ALTER TABLE usuarios ADD COLUMN {col} {typ}")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_usuarios_google_sub ON usuarios (google_sub)")
        c.execute("CREATE TABLE IF NOT EXISTS email_codigos (usuario_id INTEGER PRIMARY KEY, code_hash TEXT NOT NULL, caduca REAL NOT NULL, intentos INTEGER DEFAULT 0)")
        c.execute("CREATE TABLE IF NOT EXISTS codigos_recuperacion (usuario_id INTEGER NOT NULL, code_hash TEXT NOT NULL)")
        c.execute("UPDATE usuarios SET plan='premium' WHERE plan='business'")
        c.commit()
    finally:
        c.close()
    _INIT.add(os.path.abspath(db or DB))

def _con(db=None):
    if os.path.abspath(db or DB) not in _INIT: init_db(db)
    return _db.connect(db or DB, timeout=30)

def get_plan(usuario_id: int, db: str | None = None) -> str | None:
    """Devuelve el plan del usuario ('free' si no tiene) o None si el usuario no existe."""
    c = _con(db)
    try:
        r = c.execute("SELECT plan FROM usuarios WHERE id=?", (usuario_id,)).fetchone()
    finally:
        c.close()
    return None if r is None else (r[0] or "free")

def set_plan(usuario_id: int, plan: str, db: str | None = None) -> None:
    """Asigna plan (uno de PLANES). ValueError si plan inválido o usuario inexistente."""
    plan = (plan or "").strip().lower()
    if plan not in PLANES: raise ValueError(f"plan inválido: {plan!r} (válidos: {', '.join(PLANES)})")
    c = _con(db)
    try:
        if c.execute("UPDATE usuarios SET plan=? WHERE id=?", (plan, usuario_id)).rowcount == 0:
            raise ValueError("usuario no existe")
        c.commit()
    finally:
        c.close()

def _hash(password, salt, iters: int = ITER):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iters)).hex()

_DUMMY_SALT = os.urandom(16)
_EMAIL_RE = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+$")

def _norm_nif(n):
    return (n or "").upper().replace("-", "").replace(" ", "").strip()

# ---------- Reglas de registro ----------
DESECHABLES = frozenset("""mailinator.com guerrillamail.com guerrillamail.net sharklasers.com grr.la 10minutemail.com 10minutemail.net
temp-mail.org tempmail.com tempmail.net tempmailo.com yopmail.com yopmail.net trashmail.com trashmail.de getnada.com nada.email
dispostable.com maildrop.cc fakeinbox.com throwawaymail.com mohmal.com emailondeck.com mintemail.com spamgourmet.com
mailnesia.com tempr.email discard.email moakt.com burnermail.io inboxkitten.com""".split())
COMUNES = frozenset("""1234567890 12345678910 contraseña1 contrasena1 password123 password1 qwerty1234 qwertyuiop1 abcdefg123
abc1234567 cuadrano123 facturas123 iloveyou12 aaaaaaaa11""".split())
MAX_REGISTROS_IP = 5   # por hora


def validar_password(pw: str, email: str = "") -> str | None:
    """Mensaje de error o None: 10+ caracteres, letras y números, ni el correo ni una contraseña típica."""
    pw = pw or ""
    if len(pw) < 10: return "La contraseña debe tener al menos 10 caracteres, con letras y números."
    if not re.search(r"[^\W\d_]", pw) or not re.search(r"\d", pw): return "La contraseña debe tener al menos 10 caracteres, con letras y números."
    if pw.lower() in COMUNES or (email and email.split("@")[0].lower() in pw.lower() and len(email.split("@")[0]) >= 4):
        return "Esa contraseña es demasiado fácil de adivinar."
    return None


def email_desechable(email: str) -> bool:
    dom = (email or "").rsplit("@", 1)[-1].strip().lower()
    return any(dom == d or dom.endswith("." + d) for d in DESECHABLES)


def register(email: str, password: str, nif: str, db: str | None = None, tipo: str = "autonomo", ip: str | None = None,
             verificado: bool = True) -> int:
    """Crea usuario y SIEMPRE un cliente nuevo propio (nunca enlaza a uno existente). Devuelve id.
    ValueError (mensaje para el usuario) si algo no vale: correo, contraseña, NIF/CIF, ya registrados o demasiados
    registros desde la misma IP. verificado=False deja la cuenta pendiente de confirmar el correo con un código."""
    email = (email or "").strip().lower()
    if not email or not password:
        raise ValueError("email y contraseña obligatorios")
    _validar_correo(email)
    err = validar_password(password, email)
    if err: raise ValueError(err)
    salt = os.urandom(16)
    return _alta(email, nif, tipo, ip, db, (_hash(password, salt), salt.hex(), ITER), verificado)


def register_sin_nif(email: str, password: str, nombre: str = "", db: str | None = None, ip: str | None = None,
                     verificado: bool = True) -> int:
    """Alta de la app nueva (API v1): correo, contraseña y nombre; el NIF/CIF se pide después (PATCH /me) y hasta entonces
    no se lee ningún documento. Mismas reglas que register() para el correo, la contraseña y los registros por IP."""
    email = (email or "").strip().lower()
    if not email or not password:
        raise ValueError("email y contraseña obligatorios")
    _validar_correo(email)
    err = validar_password(password, email)
    if err: raise ValueError(err)
    salt = os.urandom(16)
    return _alta(email, None, "autonomo", ip, db, (_hash(password, salt), salt.hex(), ITER), verificado, nombre=nombre)


def register_google(email: str, sub: str, nif: str | None, db: str | None = None, tipo: str = "autonomo", ip: str | None = None,
                    nombre: str | None = None) -> int:
    """Alta con «Iniciar sesión con Google»: sin contraseña (se puede crear después), correo ya verificado por Google y
    enlazada a su identificador (sub). Mismas reglas que register() para el correo, el NIF/CIF y los registros por IP.
    nif=None (API v1): el NIF/CIF se pide después."""
    email = (email or "").strip().lower()
    if not email or not sub: raise ValueError("Falta la cuenta de Google.")
    _validar_correo(email)
    return _alta(email, nif, tipo, ip, db, None, True, google_sub=sub, nombre=nombre)


def _validar_correo(email: str) -> None:
    if len(email) > 254 or not _EMAIL_RE.match(email):
        raise ValueError("El correo electrónico no es válido.")
    if email_desechable(email):
        raise ValueError("Usa un correo real: no admitimos direcciones temporales.")


def _alta(email: str, nif: str, tipo: str, ip: str | None, db: str | None, pw: tuple | None, verificado: bool,
          google_sub: str | None = None, nombre: str | None = None) -> int:
    """Crea SIEMPRE un cliente nuevo y su usuario. pw = (hash, salt, iteraciones), o None en una cuenta solo con Google.
    nif=None: cliente aún sin NIF/CIF (se completa después)."""
    import time
    from core.motor import nif_valido
    if nif is not None and not nif_valido(_norm_nif(nif)):
        raise ValueError("Ese NIF/CIF no es válido (revisa la letra o el dígito de control).")
    tipo = (tipo or "").strip().lower()
    if tipo not in TIPOS:
        raise ValueError(f"tipo invalido: {tipo!r} (validos: {', '.join(TIPOS)})")
    c = _con(db)
    try:
        if ip:
            _fallos_tabla(c)
            if _contar(c, "reg:" + ip, time.time() - 3600) >= MAX_REGISTROS_IP:
                raise ValueError("Demasiados registros desde esta conexión. Inténtalo dentro de una hora.")
            c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", ("reg:" + ip, time.time())); c.commit()
        if c.execute("SELECT 1 FROM usuarios WHERE email=?", (email,)).fetchone():
            raise ValueError("email ya registrado")
        try:
            cli = c.execute("INSERT INTO clientes (nombre,nif,tipo) VALUES (?,?,?)",
                            ((nombre or "").strip()[:80] or email.split("@")[0], _norm_nif(nif) or None, tipo)).lastrowid
        except _db.IntegrityError:
            raise ValueError("NIF ya registrado")
        h, salt, iters = pw or (None, None, None)
        try:
            cur = c.execute("INSERT INTO usuarios (email,password_hash,salt,cliente_id,created_at,pw_iter,email_verificado,google_sub) "
                            "VALUES (?,?,?,?,?,?,?,?)",
                            (email, h, salt, cli, datetime.now(timezone.utc).isoformat(), iters, 1 if verificado else 0, google_sub))
        except _db.IntegrityError:
            c.rollback(); raise ValueError("email ya registrado")
        c.commit()
        return cur.lastrowid
    finally:
        c.close()

MAX_FALLOS, VENTANA = 5, 900   # 5 fallos en 15 min bloquean ese email
MAX_FALLOS_IP = 20              # y 20 fallos en 15 min bloquean esa IP
# Fallos guardados en la BD (tabla login_fallos): comunes a todas las instancias de Cloud Run.

FALLOS_SCHEMA = "CREATE TABLE IF NOT EXISTS login_fallos (clave TEXT NOT NULL, ts REAL NOT NULL)"


def _fallos_tabla(c) -> None:
    from core import esquema
    if not esquema.LISTO: c.execute(FALLOS_SCHEMA)   # la API ya la creó al arrancar (core.esquema): sin DDL en las peticiones


def _fallos_con(db=None):
    c = _con(db)
    _fallos_tabla(c)
    return c

def _claves(email: str, ip: str | None) -> list:
    return [("e:" + email, MAX_FALLOS)] + ([("ip:" + ip, MAX_FALLOS_IP)] if ip else [])

def bloqueado(email: str, ip: str | None = None, db: str | None = None) -> bool:
    import time
    email = (email or "").strip().lower(); desde = time.time() - VENTANA
    c = _fallos_con(db)
    try:
        c.execute("DELETE FROM login_fallos WHERE ts<?", (time.time() - 3600,)); c.commit()   # 1 h: hay límites por hora (registro, reset, códigos)
        return any(c.execute("SELECT COUNT(*) FROM login_fallos WHERE clave=? AND ts>=?", (k, desde)).fetchone()[0] >= m
                   for k, m in _claves(email, ip))
    finally:
        c.close()

def login(email: str, password: str, db: str | None = None, ip: str | None = None) -> dict | None:
    """Devuelve dict {id,email,cliente_id,created_at} o None (tambien si el email o la IP estan bloqueados)."""
    import time
    email = (email or "").strip().lower()
    if bloqueado(email, ip, db):
        return None
    u = _login(email, password, db)
    c = _fallos_con(db)
    try:
        if u is None:
            for k, _ in _claves(email, ip):
                c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (k, time.time()))
        else:
            c.execute("DELETE FROM login_fallos WHERE clave=?", ("e:" + email,))
        c.commit()
    finally:
        c.close()
    return u

def _login(email: str, password: str, db: str | None = None) -> dict | None:
    c = _con(db)
    try:
        r = c.execute("SELECT id,email,password_hash,salt,cliente_id,created_at,plan,pw_iter FROM usuarios WHERE email=?",
                      (email,)).fetchone()
        if not r or not password or not r[2] or not r[3]:
            _hash(password or "x", _DUMMY_SALT)   # mismo coste aunque el email no exista (no revela qué emails hay)
            return None
        iters = int(r[7] or ITER_LEGACY)
        if not hmac.compare_digest(_hash(password, bytes.fromhex(r[3]), iters), r[2]):
            return None
        if iters < ITER:   # rehash transparente al iterar más
            salt = os.urandom(16)
            c.execute("UPDATE usuarios SET password_hash=?, salt=?, pw_iter=? WHERE id=?", (_hash(password, salt), salt.hex(), ITER, r[0]))
            c.commit()
    finally:
        c.close()
    return {"id": r[0], "email": r[1], "cliente_id": r[4], "created_at": r[5], "plan": r[6] or "free"}

def usuario_google(sub: str, email: str, autoritativo: bool, db: str | None = None) -> dict | None:
    """«Iniciar sesión con Google»: el usuario de esa cuenta de Google (mismo dict que login()), o None si no tiene cuenta
    (hay que completar el alta). La primera vez se enlaza por correo solo si Google es la autoridad de ese correo (Gmail o
    Google Workspace): si no, ValueError y se entra con la contraseña."""
    email = (email or "").strip().lower()
    q = "SELECT id, email, cliente_id, created_at, plan, google_sub FROM usuarios WHERE "
    c = _con(db)
    try:
        r = c.execute(q + "google_sub=?", (sub,)).fetchone() if sub else None
        if not r:
            r = c.execute(q + "email=?", (email,)).fetchone()
            if r and r[5] and r[5] != sub:
                raise ValueError("Esta cuenta ya está enlazada con otra cuenta de Google. Entra con esa o con tu contraseña.")
            if r and not autoritativo:
                raise ValueError("Ya tienes una cuenta con ese correo: entra con tu contraseña.")
            if r:
                c.execute("UPDATE usuarios SET google_sub=?, email_verificado=1 WHERE id=?", (sub, r[0])); c.commit()
    finally:
        c.close()
    return {"id": r[0], "email": r[1], "cliente_id": r[2], "created_at": r[3], "plan": r[4] or "free"} if r else None

def tiene_password(usuario_id: int, db: str | None = None) -> bool:
    """False en las cuentas creadas con Google que aún no tienen contraseña."""
    c = _con(db)
    try:
        r = c.execute("SELECT password_hash FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    return bool(r and r[0])

def registrar_fallo(email: str, ip: str | None = None, db: str | None = None) -> None:
    """Cuenta un intento fallido que no pasa por login() (p. ej. un código de 2FA mal escrito en la API): bloqueado() lo ve."""
    import time
    c = _fallos_con(db)
    try:
        for k, _ in _claves((email or "").strip().lower(), ip):
            c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (k, time.time()))
        c.commit()
    finally:
        c.close()

def usuario_por_email(email: str, db: str | None = None) -> dict | None:
    """Mismo dict que login() para un correo, sin contraseña (p. ej. tras confirmar el correo con su código)."""
    c = _con(db)
    try:
        r = c.execute("SELECT id, email, cliente_id, created_at, plan FROM usuarios WHERE email=?", ((email or "").strip().lower(),)).fetchone()
    finally:
        c.close()
    return {"id": r[0], "email": r[1], "cliente_id": r[2], "created_at": r[3], "plan": r[4] or "free"} if r else None

def proveedores(usuario_id: int, db: str | None = None) -> list[str]:
    """Con qué puede entrar: 'password' y/o 'google'."""
    c = _con(db)
    try:
        r = c.execute("SELECT password_hash, google_sub FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    return ([] if not r else ["password"] * bool(r[0]) + ["google"] * bool(r[1]))

def _password_ok(usuario_id: int, email: str, password: str, db: str | None) -> bool:
    """Contraseña correcta; sin contraseña (cuenta solo con Google) no hay nada que comprobar."""
    return not tiene_password(usuario_id, db) or _login(email, password or "", db) is not None

def _selftest():
    tmp = os.path.join(tempfile.mkdtemp(), "test.db")
    src = sqlite3.connect(DB, timeout=30); dst = sqlite3.connect(tmp)
    src.backup(dst); src.close(); dst.close()
    c = sqlite3.connect(tmp)
    c.execute("INSERT INTO clientes (nombre,nif) VALUES ('Test','X0000000T')"); c.commit()
    n0 = c.execute("SELECT count(*) FROM clientes").fetchone()[0]; c.close()
    uid = register("  Test@Example.COM ", "secreta123", "y0000000y", db=tmp)
    c = sqlite3.connect(tmp)
    assert c.execute("SELECT count(*) FROM clientes").fetchone()[0] == n0 + 1
    cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
    assert c.execute("SELECT nif FROM clientes WHERE id=?", (cid,)).fetchone()[0] == "Y0000000Y"; c.close()
    assert login("test@example.com", "secreta123", db=tmp)["id"] == uid
    assert login("TEST@example.com", "mala", db=tmp) is None
    assert get_plan(uid, db=tmp) == "free" and login("test@example.com", "secreta123", db=tmp)["plan"] == "free"
    set_plan(uid, "Pro", db=tmp); assert get_plan(uid, db=tmp) == "pro"; set_plan(uid, "premium", db=tmp); assert login("test@example.com", "secreta123", db=tmp)["plan"] == "premium"
    assert get_plan(999999, db=tmp) is None
    for bad in ((uid, "gold"), (uid, "business"), (999999, "pro")):
        try: set_plan(*bad, db=tmp); raise AssertionError("debía fallar")
        except ValueError: pass
    assert login("nadie@x.com", "secreta123", db=tmp) is None
    for args in (("test@example.com", "otra", "Z0000000Z"), ("b@x.com", "p", "X0000000T")):
        try: register(*args, db=tmp); raise AssertionError("debía fallar")
        except ValueError: pass
    shutil.rmtree(os.path.dirname(tmp))
    print("selftest OK")

if __name__ == "__main__":
    _selftest()


# ---------- Restablecer contraseña ----------
RESET_TTL = 1800                       # 30 min
MAX_RESET_EMAIL, MAX_RESET_IP = 3, 10  # por hora

def _reset_con(db=None):
    c = _fallos_con(db)
    c.execute("CREATE TABLE IF NOT EXISTS reset_tokens (token_hash TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL, caduca REAL NOT NULL)")
    return c

def _contar(c, clave: str, desde: float) -> int:
    return c.execute("SELECT COUNT(*) FROM login_fallos WHERE clave=? AND ts>=?", (clave, desde)).fetchone()[0]

def solicitar_reset(email: str, ip: str | None = None, db: str | None = None, enlace: str | None = None) -> None:
    """Envía el enlace de restablecer si el email existe. No devuelve nada: la respuesta al usuario debe ser
    siempre la misma ("Si existe una cuenta con ese correo, te hemos enviado un enlace").
    enlace: plantilla con {token} (la app nueva: https://app.cuadrano.com/restablecer?token={token})."""
    import secrets, time
    email = (email or "").strip().lower(); ahora = time.time()
    c = _reset_con(db)
    try:
        if _contar(c, "re:" + email, ahora - 3600) >= MAX_RESET_EMAIL: return
        if ip and _contar(c, "rip:" + ip, ahora - 3600) >= MAX_RESET_IP: return
        for k in ["re:" + email] + (["rip:" + ip] if ip else []):
            c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (k, ahora))
        c.execute("DELETE FROM reset_tokens WHERE caduca<?", (ahora,))
        u = c.execute("SELECT id FROM usuarios WHERE email=?", (email,)).fetchone()
        tok = None
        if u:
            tok = secrets.token_urlsafe(32)
            c.execute("DELETE FROM reset_tokens WHERE usuario_id=?", (u[0],))
            c.execute("INSERT INTO reset_tokens (token_hash, usuario_id, caduca) VALUES (?,?,?)",
                      (hashlib.sha256(tok.encode()).hexdigest(), u[0], ahora + RESET_TTL))
        c.commit()
    finally:
        c.close()
    if tok:
        from core import mailer
        url = enlace.replace("{token}", tok) if enlace else f"{(config.app_url() or '').rstrip('/')}/?page=reset&token={tok}"
        mailer.enviar(email, "Restablece tu contraseña de Cuadrano",
                      "Hola,\n\nPara elegir una contraseña nueva abre este enlace (caduca en 30 minutos y solo sirve una vez):\n"
                      f"{url}\n\nSi no lo has pedido tú, ignora este correo: tu contraseña no cambia.\n\nCuadrano")

def restablecer(token: str, nueva: str, db: str | None = None) -> bool:
    """Cambia la contraseña con un token válido (un solo uso, 30 min). ValueError si la contraseña es corta."""
    import time
    err = validar_password(nueva)
    if err: raise ValueError(err)
    h = hashlib.sha256((token or "").encode()).hexdigest()
    c = _reset_con(db)
    try:
        r = c.execute("SELECT usuario_id, caduca FROM reset_tokens WHERE token_hash=?", (h,)).fetchone()
        if not r: return False
        c.execute("DELETE FROM reset_tokens WHERE usuario_id=?", (r[0],))
        if r[1] < time.time(): c.commit(); return False
        salt = os.urandom(16)
        c.execute("UPDATE usuarios SET password_hash=?, salt=?, pw_iter=? WHERE id=?", (_hash(nueva, salt), salt.hex(), ITER, r[0]))
        em = c.execute("SELECT email FROM usuarios WHERE id=?", (r[0],)).fetchone()
        if em: c.execute("DELETE FROM login_fallos WHERE clave=?", ("e:" + em[0],))
        c.execute(_SES_SCHEMA); c.execute("DELETE FROM sesiones WHERE usuario_id=?", (r[0],))   # cierra la sesión en todos los dispositivos
        c.commit()
        return True
    finally:
        c.close()


def cambiar_password(usuario_id: int, actual: str, nueva: str, db: str | None = None) -> str | None:
    """Ajustes: cambia la contraseña comprobando la actual (o la crea, en una cuenta hecha con Google que aún no tiene).
    Cierra todas las sesiones (el llamante abre una nueva). Devuelve un mensaje de error o None."""
    err = validar_password(nueva)
    if err: return err
    c = _con(db)
    try:
        r = c.execute("SELECT email FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r or not _password_ok(usuario_id, r[0], actual, db): return "La contraseña actual no es correcta."
    salt = os.urandom(16)
    c = _ses_con(db)
    try:
        c.execute("UPDATE usuarios SET password_hash=?, salt=?, pw_iter=? WHERE id=?", (_hash(nueva, salt), salt.hex(), ITER, int(usuario_id)))
        c.execute("DELETE FROM sesiones WHERE usuario_id=?", (int(usuario_id),))
        c.commit()
    finally:
        c.close()
    return None


# ---------- Sesiones (cookie): seguir dentro al recargar la página ----------
# En la cookie va un token aleatorio; en la BD solo su SHA-256. Caduca a los 30 días y se borra al cerrar sesión
# o al restablecer la contraseña.
SESION_TTL = 30 * 86400
_SES_SCHEMA = "CREATE TABLE IF NOT EXISTS sesiones (token_hash TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL, caduca REAL NOT NULL)"

def _ses_con(db=None):
    from core import esquema
    c = _con(db)
    if not esquema.LISTO: c.execute(_SES_SCHEMA)   # la API ya la creó al arrancar (core.esquema): sin DDL en cada petición
    return c

def _h(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()

def crear_sesion(usuario_id: int, db: str | None = None) -> str:
    """Token nuevo para la cookie de sesión (32 bytes aleatorios)."""
    import secrets, time
    tok, ahora = secrets.token_urlsafe(32), time.time()
    c = _ses_con(db)
    try:
        c.execute("DELETE FROM sesiones WHERE caduca<?", (ahora,))
        c.execute("INSERT INTO sesiones (token_hash, usuario_id, caduca) VALUES (?,?,?)", (_h(tok), int(usuario_id), ahora + SESION_TTL))
        c.commit()
    finally:
        c.close()
    return tok

def usuario_por_sesion(token: str | None, db: str | None = None) -> dict | None:
    """Usuario de un token de sesión válido (mismo dict que login()) o None."""
    import time
    if not token or len(token) > 200: return None
    c = _ses_con(db)
    try:
        r = c.execute("""SELECT u.id, u.email, u.cliente_id, u.created_at, u.plan FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id
                         WHERE s.token_hash=? AND s.caduca>?""", (_h(token), time.time())).fetchone()
    finally:
        c.close()
    return {"id": r[0], "email": r[1], "cliente_id": r[2], "created_at": r[3], "plan": r[4] or "free"} if r else None

def cerrar_sesion(token: str | None, db: str | None = None) -> None:
    if not token: return
    c = _ses_con(db)
    try:
        c.execute("DELETE FROM sesiones WHERE token_hash=?", (_h(token),)); c.commit()
    finally:
        c.close()


# ---------- Verificación del correo (código de 6 cifras) ----------
CODIGO_TTL, CODIGO_INTENTOS = 900, 5   # 15 min, 5 intentos por código
MAX_CODIGOS_HORA, MAX_FALLOS_CODIGO_HORA = 5, 10   # por cuenta y hora, sumando todos los códigos (pedir otro no reinicia)


def verificacion_obligatoria() -> bool:
    """Solo se exige confirmar el correo si podemos enviarlo (RESEND_API_KEY); sin envío, la cuenta queda verificada."""
    return bool(os.getenv("RESEND_API_KEY"))


def email_verificado(usuario_id: int, db: str | None = None) -> bool:
    c = _con(db)
    try:
        r = c.execute("SELECT email_verificado FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    return bool(r) and r[0] != 0   # NULL = cuenta anterior a la verificación


def enviar_codigo(usuario_id: int, db: str | None = None) -> bool:
    """Genera un código nuevo (sustituye al anterior) y lo manda al correo del usuario. True si se envió."""
    import secrets, time
    cod = f"{secrets.randbelow(1_000_000):06d}"
    c = _fallos_con(db)
    try:
        r = c.execute("SELECT email FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
        if not r: return False
        if _contar(c, f"evs:{int(usuario_id)}", time.time() - 3600) >= MAX_CODIGOS_HORA: return False   # ni bombardeo ni más intentos
        c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (f"evs:{int(usuario_id)}", time.time()))
        c.execute("DELETE FROM email_codigos WHERE usuario_id=?", (int(usuario_id),))
        c.execute("INSERT INTO email_codigos (usuario_id, code_hash, caduca, intentos) VALUES (?,?,?,0)",
                  (int(usuario_id), _h("email:" + cod), time.time() + CODIGO_TTL))
        c.commit()
    finally:
        c.close()
    from core import mailer
    return mailer.enviar(r[0], f"{cod} es tu código de Cuadrano",
                         f"Hola,\n\nTu código para confirmar el correo en Cuadrano es:\n\n    {cod}\n\nCaduca en 15 minutos. "
                         "Si no has creado una cuenta, ignora este mensaje.\n\nCuadrano")


def verificar_codigo(usuario_id: int, codigo: str, db: str | None = None) -> str | None:
    """Comprueba el código del correo. None = verificado; si no, el mensaje de error."""
    import time
    c = _fallos_con(db)
    try:
        if _contar(c, f"ev:{int(usuario_id)}", time.time() - 3600) >= MAX_FALLOS_CODIGO_HORA:
            return "Demasiados intentos. Espera una hora y pide un código nuevo."
        r = c.execute("SELECT code_hash, caduca, intentos FROM email_codigos WHERE usuario_id=?", (int(usuario_id),)).fetchone()
        if not r: return "Pide un código nuevo."
        if r[1] < time.time() or r[2] >= CODIGO_INTENTOS:
            c.execute("DELETE FROM email_codigos WHERE usuario_id=?", (int(usuario_id),)); c.commit()
            return "El código ha caducado. Pide uno nuevo."
        if not hmac.compare_digest(r[0], _h("email:" + re.sub(r"\D", "", codigo or ""))):
            c.execute("UPDATE email_codigos SET intentos=intentos+1 WHERE usuario_id=?", (int(usuario_id),))
            c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (f"ev:{int(usuario_id)}", time.time())); c.commit()
            return "Código incorrecto."
        c.execute("DELETE FROM email_codigos WHERE usuario_id=?", (int(usuario_id),))
        c.execute("UPDATE usuarios SET email_verificado=1 WHERE id=?", (int(usuario_id),)); c.commit()
        return None
    finally:
        c.close()


# ---------- Verificación en dos pasos (TOTP, RFC 6238: Google Authenticator, Authy, 1Password...) ----------
def _totp(secret_b32: str, paso: int) -> str:
    import base64, struct
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)
    h = hmac.new(key, struct.pack(">Q", paso), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def _secreto_guardado(s: str) -> str:
    """El secreto TOTP se guarda cifrado con TOKEN_ENC_KEY si existe (Fernet); en local sin clave, tal cual."""
    if not s: return s
    try:
        from core.google_oauth import cifrar
        return "enc:" + cifrar(s)
    except Exception:  # noqa: BLE001
        return s


def _secreto_leido(s: str | None) -> str | None:
    if s and s.startswith("enc:"):
        from core.google_oauth import descifrar
        return descifrar(s[4:])
    return s


def totp_nuevo(usuario_id: int, db: str | None = None) -> tuple[str, str]:
    """Empieza a activar el 2FA: secreto nuevo (aún inactivo) y la URI otpauth:// para el QR. -> (secreto, uri)."""
    import base64, secrets, urllib.parse
    sec = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    c = _con(db)
    try:
        email = c.execute("SELECT email FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()[0]
        c.execute("UPDATE usuarios SET totp_secret=?, totp_activo=0, totp_ultimo=NULL WHERE id=?", (_secreto_guardado(sec), int(usuario_id)))
        c.commit()
    finally:
        c.close()
    uri = f"otpauth://totp/Cuadrano:{urllib.parse.quote(email)}?secret={sec}&issuer=Cuadrano&digits=6&period=30"
    return sec, uri


def totp_comprobar(usuario_id: int, codigo: str, db: str | None = None) -> bool:
    """Código de 6 cifras válido (±30 s) y no usado antes (cada código vale una vez)."""
    import time
    cod = re.sub(r"\D", "", codigo or "")
    if len(cod) != 6: return False
    c = _con(db)
    try:
        r = c.execute("SELECT totp_secret, totp_ultimo FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
        sec = _secreto_leido(r[0]) if r else None
        if not sec: return False
        ahora = int(time.time() // 30)
        for paso in (ahora - 1, ahora, ahora + 1):
            if hmac.compare_digest(_totp(sec, paso), cod) and (r[1] is None or paso > int(r[1])):
                c.execute("UPDATE usuarios SET totp_ultimo=? WHERE id=?", (paso, int(usuario_id))); c.commit()
                return True
        return False
    finally:
        c.close()


def totp_activar(usuario_id: int, codigo: str, db: str | None = None) -> list[str] | None:
    """Confirma el 2FA con un primer código. Devuelve 8 códigos de recuperación (se muestran una sola vez) o None."""
    import secrets
    if not totp_comprobar(usuario_id, codigo, db): return None
    codigos = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(8)]
    c = _con(db)
    try:
        c.execute("UPDATE usuarios SET totp_activo=1 WHERE id=?", (int(usuario_id),))
        c.execute("DELETE FROM codigos_recuperacion WHERE usuario_id=?", (int(usuario_id),))
        for k in codigos:
            c.execute("INSERT INTO codigos_recuperacion (usuario_id, code_hash) VALUES (?,?)", (int(usuario_id), _h("rec:" + k)))
        c.commit()
    finally:
        c.close()
    return codigos


def totp_activo(usuario_id: int, db: str | None = None) -> bool:
    c = _con(db)
    try:
        r = c.execute("SELECT totp_activo FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    return bool(r and r[0])


MAX_2FA, VENTANA_2FA = 5, 900   # 5 códigos mal en 15 min bloquean el 2FA de esa cuenta (en la BD: vale en todas las instancias)


def demasiados_2fa(usuario_id: int, db: str | None = None) -> bool:
    import time
    c = _fallos_con(db)
    try:
        return _contar(c, f"2fa:{int(usuario_id)}", time.time() - VENTANA_2FA) >= MAX_2FA
    finally:
        c.close()


def segundo_paso(usuario_id: int, codigo: str, db: str | None = None) -> bool:
    """Login con 2FA: vale un código de la app o un código de recuperación (que se gasta). Con MAX_2FA fallos en
    VENTANA_2FA no se comprueba nada (False) aunque el código sea bueno: el límite no depende de la sesión del navegador."""
    import time
    if demasiados_2fa(usuario_id, db): return False
    ok = totp_comprobar(usuario_id, codigo, db)
    k = (codigo or "").strip().lower()
    c = _fallos_con(db)
    try:
        if not ok and c.execute("SELECT 1 FROM codigos_recuperacion WHERE usuario_id=? AND code_hash=?", (int(usuario_id), _h("rec:" + k))).fetchone():
            c.execute("DELETE FROM codigos_recuperacion WHERE usuario_id=? AND code_hash=?", (int(usuario_id), _h("rec:" + k)))
            ok = True
        if ok: c.execute("DELETE FROM login_fallos WHERE clave=?", (f"2fa:{int(usuario_id)}",))
        else: c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (f"2fa:{int(usuario_id)}", time.time()))
        c.commit()
        return ok
    finally:
        c.close()


def totp_desactivar(usuario_id: int, password: str, codigo: str, db: str | None = None) -> str | None:
    """Quitar el 2FA exige la contraseña (si la cuenta tiene) y un código válido."""
    c = _con(db)
    try:
        r = c.execute("SELECT email FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r or not _password_ok(usuario_id, r[0], password, db): return "La contraseña no es correcta."
    if not segundo_paso(usuario_id, codigo, db): return "El código no es correcto."
    c = _con(db)
    try:
        c.execute("UPDATE usuarios SET totp_activo=0, totp_secret=NULL, totp_ultimo=NULL WHERE id=?", (int(usuario_id),))
        c.execute("DELETE FROM codigos_recuperacion WHERE usuario_id=?", (int(usuario_id),)); c.commit()
    finally:
        c.close()
    return None


# ---------- Preferencias ----------
PREFS = ("pref_tema", "pref_avisos_plazos", "pref_resumen_semanal")


def preferencias(usuario_id: int, db: str | None = None) -> dict:
    c = _con(db)
    try:
        r = c.execute(f"SELECT {', '.join(PREFS)} FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    d = dict(zip(PREFS, r or (None, 1, 0)))
    return {"tema": d["pref_tema"] or "auto", "avisos_plazos": d["pref_avisos_plazos"] != 0, "resumen_semanal": bool(d["pref_resumen_semanal"])}


def guardar_preferencias(usuario_id: int, tema: str, avisos_plazos: bool, resumen_semanal: bool, db: str | None = None) -> None:
    if tema not in ("auto", "light", "dark"): tema = "auto"
    c = _con(db)
    try:
        c.execute("UPDATE usuarios SET pref_tema=?, pref_avisos_plazos=?, pref_resumen_semanal=? WHERE id=?",
                  (tema, int(bool(avisos_plazos)), int(bool(resumen_semanal)), int(usuario_id)))
        c.commit()
    finally:
        c.close()


# ---------- Eliminar la cuenta ----------
def eliminar_cuenta(usuario_id: int, password: str, codigo: str | None = None, db: str | None = None) -> str | None:
    """Borra al usuario y TODO su espacio: facturas, archivos, buzón de reenvío, Telegram, Google (revocado), sesiones y
    códigos. Exige la contraseña si la cuenta tiene (y el código si tiene 2FA). Con una suscripción activa hay que
    cancelarla antes. Devuelve un mensaje de error o None."""
    c = _con(db)
    try:
        r = c.execute("SELECT email, cliente_id, stripe_status FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r: return "La cuenta no existe."
    email, cid, stripe_status = r
    if not _password_ok(usuario_id, email, password, db): return "La contraseña no es correcta."
    if totp_activo(usuario_id, db) and not segundo_paso(usuario_id, codigo or "", db): return "El código de verificación no es correcto."
    if stripe_status in ("active", "trialing", "past_due"):
        return "Tienes una suscripción activa: cancélala en Plan (o escríbenos) y vuelve a intentarlo."
    try:
        from core import google_oauth
        google_oauth.desconectar(cid)
    except Exception:  # noqa: BLE001  (sin conexión de Google o sin clave: se borra igualmente abajo)
        pass
    try:
        from core import storage
        storage.borrar_prefijo(f"sync/{int(cid)}"); storage.borrar_prefijo(f"archivo/{int(cid)}")
    except Exception:  # noqa: BLE001
        pass
    c = _con(db)
    try:
        for tabla, col, val in (("facturas", "cliente_id", cid), ("factura_textos", "cliente_id", cid), ("no_detectadas", "cliente_id", cid),
                                ("escaneos_estado", "cliente_id", cid), ("ia_dia", "cliente_id", cid), ("alertas", "cliente_id", cid), ("reglas_aprendidas", "cliente_id", cid), ("fiscal_codigos", "usuario_id", usuario_id), ("email_buzones", "cliente_id", cid), ("telegram_chats", "cliente_id", cid),
                                ("telegram_codigos", "cliente_id", cid), ("google_tokens", "cliente_id", cid), ("oauth_states", "cliente_id", cid),
                                ("imap_carpetas", "cliente_id", cid), ("imap_cuentas", "cliente_id", cid),
                                ("sync_manual", "cliente_id", cid), ("facturas_cambios", "cliente_id", cid), ("sesiones", "usuario_id", usuario_id),
                                ("reset_tokens", "usuario_id", usuario_id), ("email_codigos", "usuario_id", usuario_id),
                                ("codigos_recuperacion", "usuario_id", usuario_id)):
            try:
                c.execute(f"DELETE FROM {tabla} WHERE {col}=?", (int(val),)); c.commit()
            except Exception:  # noqa: BLE001  (tabla que aún no existe en esta BD)
                c.rollback()
        _fallos_tabla(c)
        c.execute("DELETE FROM login_fallos WHERE clave=?", ("e:" + email,))
        c.execute("DELETE FROM usuarios WHERE id=?", (int(usuario_id),))
        c.execute("DELETE FROM clientes WHERE id=?", (int(cid),))
        c.commit()
    finally:
        c.close()
    return None


def marcar_terminos(usuario_id: int, db: str | None = None, cliente_en: str | None = None) -> str:
    """Guarda la aceptación de Términos y Privacidad: hora UTC del servidor + config.TERMINOS_VERSION (la hora que diga el
    cliente solo se guarda aparte, como referencia). Devuelve la hora guardada."""
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    c = _con(db)
    try:
        _cols_terminos(c)
        c.execute("UPDATE usuarios SET terminos_aceptados_en=?, terminos_version=?, terminos_cliente_en=? WHERE id=?",
                  (ahora, config.TERMINOS_VERSION, (str(cliente_en)[:40] if cliente_en else None), int(usuario_id)))
        c.commit()
    finally:
        c.close()
    return ahora


# ---------- plan elegido al darse de alta (?plan=pro|founder): pago pendiente, en la BD para cualquier dispositivo ----------
def _cols_terminos(c) -> None:
    from core import esquema
    if esquema.LISTO: return
    for col in ("terminos_aceptados_en", "terminos_version", "terminos_cliente_en"): _db.add_col(c, "usuarios", col, "TEXT")


def columnas(c) -> None:
    """Columnas de usuarios que antes se añadían al vuelo (para core.esquema, al arrancar)."""
    for col in ("terminos_aceptados_en", "terminos_version", "terminos_cliente_en"): _db.add_col(c, "usuarios", col, "TEXT")
    _db.add_col(c, "usuarios", "plan_pendiente", "TEXT"); _db.add_col(c, "usuarios", "periodo_pendiente", "TEXT")


def _cols_pendiente(c) -> None:
    from core import esquema
    if esquema.LISTO: return
    _db.add_col(c, "usuarios", "plan_pendiente", "TEXT"); _db.add_col(c, "usuarios", "periodo_pendiente", "TEXT")


def guardar_checkout_pendiente(usuario_id: int, plan: str | None, periodo: str | None = "mes", db: str | None = None) -> None:
    """Apunta (pro|founder, mes|año) para ofrecer el pago al entrar; otro plan lo borra. Nunca da Pro."""
    plan = plan if plan in ("pro", "founder") else None
    periodo = periodo if periodo in ("mes", "año") else "mes"
    c = _con(db)
    try:
        _cols_pendiente(c)
        c.execute("UPDATE usuarios SET plan_pendiente=?, periodo_pendiente=? WHERE id=?", (plan, periodo if plan else None, int(usuario_id)))
        c.commit()
    finally:
        c.close()


def checkout_pendiente(usuario_id: int, db: str | None = None) -> dict | None:
    """{'plan', 'period'} si quedan pendientes y la cuenta sigue en Free; si no, None."""
    c = _con(db)
    try:
        _cols_pendiente(c)
        r = c.execute("SELECT plan_pendiente, periodo_pendiente, plan FROM usuarios WHERE id=?", (int(usuario_id),)).fetchone()
    finally:
        c.close()
    if not r or r[0] not in ("pro", "founder") or (r[2] or "free") != "free": return None
    return {"plan": r[0], "period": r[1] or "mes"}


def descartar_checkout_pendiente(usuario_id: int, db: str | None = None, con=None) -> None:
    c = con or _con(db)
    try:
        _cols_pendiente(c)
        c.execute("UPDATE usuarios SET plan_pendiente=NULL, periodo_pendiente=NULL WHERE id=?", (int(usuario_id),))
        if con is None: c.commit()
    finally:
        if con is None: c.close()
