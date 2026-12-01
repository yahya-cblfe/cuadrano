"""Conexión a la BD y esquema (tablas clientes, facturas, telegram_chats, google_tokens).

- Sin DATABASE_URL: SQLite (facturas.db), comportamiento idéntico al de siempre.
- Con DATABASE_URL=postgres://...: Postgres vía psycopg, envuelto en PgConn, que traduce los
  placeholders '?' -> '%s', emula PRAGMA table_info / lastrowid y adapta el DDL de init_db.
Solo CREATE TABLE IF NOT EXISTS y ALTER TABLE ADD COLUMN protegidos: nunca borra ni recrea tablas."""
import re
import sqlite3
import threading
import time

import config
ROOT = config.ROOT
DB_PATH = config.DB_PATH


def is_pg() -> bool:
    return config.database_url() is not None


# --- Postgres -----------------------------------------------------------------
_PRAGMA_TI = re.compile(r"^\s*PRAGMA\s+table_info\((\w+)\)\s*$", re.I)
_INSERT_ID = re.compile(r"^\s*INSERT\s+INTO\s+(clientes|usuarios)\b", re.I)   # tablas con id serial


def _pg_sql(sql: str, params=True) -> str:
    """Traduce SQL de SQLite a Postgres (placeholders y DDL)."""
    if params: sql = sql.replace("%", "%%").replace("?", "%s")
    sql = re.sub(r"\bid INTEGER PRIMARY KEY( AUTOINCREMENT)?", "id SERIAL PRIMARY KEY", sql, flags=re.I)
    sql = re.sub(r"\bchat_id INTEGER PRIMARY KEY", "chat_id BIGINT PRIMARY KEY", sql, flags=re.I)
    sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql)
    sql = re.sub(r"ADD COLUMN (?!IF NOT EXISTS)", "ADD COLUMN IF NOT EXISTS ", sql, flags=re.I)
    return sql


class PgCursor:
    def __init__(self, cur, lastrowid=None):
        self._c, self.lastrowid = cur, lastrowid

    def execute(self, sql, params=()):
        return _pg_exec(self._c, sql, params, self)

    def fetchone(self): return self._c.fetchone()
    def fetchall(self): return self._c.fetchall()
    def __iter__(self): return iter(self._c)
    def close(self): self._c.close()
    @property
    def description(self): return self._c.description
    @property
    def rowcount(self): return self._c.rowcount


def _pg_exec(cur, sql, params, wrap=None):
    wrap = wrap or PgCursor(cur)
    m = _PRAGMA_TI.match(sql)
    if m:   # filas (cid, name, type) como PRAGMA table_info
        cur.execute("SELECT ordinal_position-1, column_name, data_type FROM information_schema.columns "
                    "WHERE table_name=%s ORDER BY ordinal_position", (m.group(1).lower(),))
        return wrap
    if sql.lstrip().upper().startswith("PRAGMA"):   # busy_timeout, etc.: no aplica
        cur.execute("SELECT 1"); return wrap
    q = _pg_sql(sql, bool(params))
    ret = bool(_INSERT_ID.match(sql)) and "RETURNING" not in q.upper()
    if ret: q = q.rstrip().rstrip(";") + " RETURNING id"
    cur.execute(q, tuple(params) if params else None)
    wrap.lastrowid = cur.fetchone()[0] if ret else None
    return wrap


# Pool mínimo de conexiones Postgres (por proceso): close() devuelve la conexión en vez de cerrarla,
# así cada rerun de Streamlit no paga TLS + auth contra Neon. Se descartan las que llevan >4 min sin uso.
_POOL, _POOL_LOCK, _POOL_MAX, _POOL_IDLE_S = [], threading.Lock(), 8, 240


def _acquire(url):
    now = time.monotonic()
    with _POOL_LOCK:
        while _POOL:
            u, raw, t = _POOL.pop()
            if u == url and not raw.closed and now - t < _POOL_IDLE_S:
                return raw
            try: raw.close()
            except Exception: pass  # noqa: BLE001
    return None


class PgConn:
    """Interfaz mínima de sqlite3.Connection sobre psycopg."""
    def __init__(self, url, raw=None, pool=True):
        if raw is None:
            import psycopg
            raw = psycopg.connect(url)
        self._c, self._url, self._done = raw, url, False
        self._pool = pool   # False: conexión propia (escaneo largo), no sale del pool ni vuelve a él
        self.ddl_lock_timeout = None   # migraciones: tope de espera de cerrojo para cada CREATE/ALTER (ver init_db)

    def execute(self, sql, params=()):
        if self.ddl_lock_timeout and sql.lstrip()[:6].upper() in ("CREATE", "ALTER "):
            # SET LOCAL: solo para esta transacción. Un SET de sesión se colaría a otros clientes por el pooler de Neon
            # (PgBouncer en modo transacción comparte las conexiones del servidor).
            self._c.cursor().execute(f"SET LOCAL lock_timeout = '{self.ddl_lock_timeout}'")
        return _pg_exec(self._c.cursor(), sql, params)

    def cursor(self): return PgCursor(self._c.cursor())
    def commit(self): self._c.commit()
    def rollback(self): self._c.rollback()
    def close(self):
        if self._done: return
        self._done = True
        try:
            if not self._c.closed:
                self._c.rollback()   # sin transacción abierta no hay ida y vuelta
                with _POOL_LOCK:
                    if self._pool and len(_POOL) < _POOL_MAX:
                        _POOL.append((self._url, self._c, time.monotonic())); return
        except Exception: pass  # noqa: BLE001
        try: self._c.close()
        except Exception: pass  # noqa: BLE001

    def __enter__(self): return self
    def __exit__(self, t, *a):
        (self.rollback if t else self.commit)()


def _errors():
    try:
        import psycopg
        return (sqlite3.IntegrityError, psycopg.IntegrityError), (sqlite3.Error, psycopg.Error)
    except ImportError:
        return (sqlite3.IntegrityError,), (sqlite3.Error,)

IntegrityError, Error = _errors()   # úsalos en except en lugar de sqlite3.*


# --- API pública ---------------------------------------------------------------
def connect(path: str | None = None, timeout: float = 30, pool: bool = True):
    """Postgres si DATABASE_URL está definida (path se ignora); si no, SQLite (por defecto facturas.db)."""
    url = config.database_url()
    if url:
        return PgConn(url, _acquire(url) if pool else None, pool)
    return sqlite3.connect(path or DB_PATH, timeout=timeout)


def add_col(c, tabla: str, col: str, tipo: str) -> None:
    """Añade la columna si no existe (ALTER protegido)."""
    if col not in [r[1] for r in c.execute(f"PRAGMA table_info({tabla})")]:
        c.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}"); c.commit()


_SCHEMA_OK = set()   # Postgres: esquema ya migrado en este proceso (por URL)


def _schema_current(c) -> bool:
    """True si el esquema ya está al día: Postgres una vez por proceso; SQLite con 3 PRAGMA baratos."""
    if isinstance(c, PgConn): return c._url in _SCHEMA_OK
    cols = lambda t: {r[1] for r in c.execute(f"PRAGMA table_info({t})")}
    return ("email" in cols("google_tokens") and bool(cols("factura_textos")) and {"file_hash", "factura_rectificada", "receptor_nombre", "alta", "por_regla"} <= cols("facturas")
            and {"tipo", "last_sync_email", "last_sync_imap", "regimen_iva", "google_scan_hora", "google_scan_minuto", "google_scan_horas", "aviso_email", "direccion", "actividad"} <= cols("clientes") and "cuentas" in cols("avisos") and bool(cols("avisos_envio")) and "confirmacion_url" in cols("email_buzones")
            and "decision" in cols("reglas_proveedor") and "usos" in cols("reglas_aprendidas") and {"clave_enc", "tipo"} <= cols("imap_cuentas")
            and {"ultimo_uid", "delta"} <= cols("imap_carpetas") and bool(cols("ia_documentos"))
            and (not cols("subscriptions") or "importe_cent" in cols("subscriptions"))
            and bool(cols("remitentes_no_factura")) and bool(cols("fichero_remitente"))
            and "updated_at" in cols("apartado")
            and bool(cols("gestor_enlaces")) and "que" in cols("gestor_visitas")
            and "deducible" in cols("facturas") and "palabras" in cols("deducible_reglas")
            and bool(cols("cobros"))
            and bool(cols("recordatorios_plazo")) and bool(cols("recordatorios_plazo_envios")))   # añade aquí cada tabla nueva


LOCK_TIMEOUT = "8s"


def cerrojo_ocupado(e: Exception) -> bool:
    """¿Falló una migración porque otra conexión tenía la tabla (lock_timeout, SQLSTATE 55P03)?"""
    return getattr(e, "sqlstate", None) == "55P03" or "lock timeout" in str(e).lower()


def init_db(c):
    """Crea/migra el esquema en la conexión dada (idempotente). Devuelve la misma conexión. En Postgres, cada CREATE/ALTER
    espera un cerrojo como mucho LOCK_TIMEOUT: si otra conexión tiene abierta una transacción sobre la tabla (la
    sincronización de cada hora), falla rápido y se reintenta, en vez de quedarse esperando y bloquear detrás de él todas
    las consultas a esa tabla (un despliegue se quedó así 4 minutos y no arrancó)."""
    if _schema_current(c): return c
    if isinstance(c, PgConn): c.ddl_lock_timeout = LOCK_TIMEOUT
    c.execute("""CREATE TABLE IF NOT EXISTS clientes (
        id INTEGER PRIMARY KEY, nombre TEXT, nif TEXT UNIQUE,
        negocio TEXT, token_google TEXT, telegram_chat TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS facturas (
        hash TEXT, cliente_id INTEGER, archivo TEXT, origen TEXT, tipo TEXT,
        fecha TEXT, anio INTEGER, trimestre INTEGER, emisor_nombre TEXT,
        emisor_nif TEXT, receptor_nif TEXT, base REAL, iva REAL, total REAL,
        cuadra INTEGER, motivo TEXT, revisada INTEGER DEFAULT 0, numero TEXT,
        PRIMARY KEY (hash, cliente_id))""")
    if isinstance(c, PgConn):   # Postgres no tiene rowid implícito: la UI usa 'rowid'
        add_col(c, "facturas", "rowid", "BIGSERIAL")
    add_col(c, "facturas", "confianza", "REAL")
    add_col(c, "facturas", "irpf", "REAL")
    add_col(c, "facturas", "iva_desglose", "TEXT")
    add_col(c, "facturas", "rectificativa", "INTEGER DEFAULT 0")
    add_col(c, "facturas", "factura_rectificada", "TEXT")
    add_col(c, "facturas", "file_hash", "TEXT")   # SHA-256 de los bytes del fichero subido
    add_col(c, "facturas", "receptor_nombre", "TEXT")
    add_col(c, "facturas", "por_regla", "INTEGER")   # 1: tipo/nombre puestos por una regla aprendida (core.reglas)
    add_col(c, "facturas", "alta", "TEXT")   # cuándo entró (ISO UTC): uso del mes por fuente (GET /usage)   # cliente de las facturas emitidas (ingresos)
    add_col(c, "facturas", "deducible", "TEXT")   # override del usuario: 'deducible' | '50' | 'no' (NULL = la regla)
    c.execute("CREATE INDEX IF NOT EXISTS idx_facturas_file_hash ON facturas (cliente_id, file_hash)"); c.commit()
    # listas de la API en SQL (core.consultas): por cuenta y fecha; el escaneo busca por (cuenta, archivo)
    c.execute("CREATE INDEX IF NOT EXISTS idx_facturas_cliente_fecha ON facturas (cliente_id, fecha)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_facturas_cliente_archivo ON facturas (cliente_id, archivo)")
    # texto del propio documento (capa de texto del PDF o transcripción de la foto), normalizado para buscar: se borra con la factura
    c.execute("""CREATE TABLE IF NOT EXISTS factura_textos (cliente_id INTEGER NOT NULL, factura_rowid BIGINT NOT NULL,
        texto TEXT NOT NULL, compacto TEXT NOT NULL, fuente TEXT, creado TEXT, original TEXT, PRIMARY KEY (cliente_id, factura_rowid))""")
    c.commit()
    for col in ("last_sync", "last_sync_gmail", "last_sync_drive", "last_sync_telegram", "telegram_chat_id"):
        add_col(c, "clientes", col, "TEXT")   # telegram_chat_id: obsoleto, se usa la tabla telegram_chats
    add_col(c, "clientes", "tipo", "TEXT NOT NULL DEFAULT 'autonomo'")   # 'autonomo' | 'sociedad'
    c.execute("""CREATE TABLE IF NOT EXISTS telegram_chats (
        chat_id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL REFERENCES clientes(id))""")
    c.execute("""CREATE TABLE IF NOT EXISTS telegram_codigos (
        codigo TEXT PRIMARY KEY, cliente_id INTEGER NOT NULL REFERENCES clientes(id), caduca TEXT NOT NULL)""")
    if isinstance(c, PgConn):   # chat_id de Telegram supera int4 (usuarios nuevos y grupos -100...)
        c.execute("ALTER TABLE telegram_chats ALTER COLUMN chat_id TYPE BIGINT"); c.commit()
    c.execute("""CREATE TABLE IF NOT EXISTS email_buzones (
        cliente_id INTEGER PRIMARY KEY REFERENCES clientes(id), codigo TEXT UNIQUE NOT NULL, confirmacion TEXT)""")
    add_col(c, "clientes", "last_sync_email", "TEXT")
    add_col(c, "email_buzones", "confirmacion_url", "TEXT")   # enlace de confirmación del reenvío de Gmail
    c.execute("""CREATE TABLE IF NOT EXISTS google_tokens (
        cliente_id INTEGER PRIMARY KEY REFERENCES clientes(id), token_enc TEXT NOT NULL, updated_at TEXT)""")
    add_col(c, "google_tokens", "email", "TEXT")   # cuenta de Google enlazada (se muestra al usuario)
    c.execute("""CREATE TABLE IF NOT EXISTS imap_cuentas (
        cliente_id INTEGER PRIMARY KEY REFERENCES clientes(id), correo TEXT NOT NULL, host TEXT NOT NULL, puerto INTEGER NOT NULL,
        clave_enc TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'conectado', fallos INTEGER NOT NULL DEFAULT 0, error TEXT,
        desde TEXT NOT NULL, ultima TEXT, updated_at TEXT)""")   # correo por IMAP: contraseña de aplicación cifrada (Fernet)
    c.execute("""CREATE TABLE IF NOT EXISTS imap_carpetas (
        cliente_id INTEGER NOT NULL REFERENCES clientes(id), carpeta TEXT NOT NULL, uidvalidity BIGINT, ultimo_uid BIGINT,
        PRIMARY KEY (cliente_id, carpeta))""")   # progreso del escaneo por carpeta (UID de 32 bits sin signo: BIGINT)
    add_col(c, "clientes", "last_sync_imap", "TEXT")
    add_col(c, "clientes", "regimen_iva", "TEXT DEFAULT 'general'")
    add_col(c, "clientes", "google_scan_activo", "INTEGER DEFAULT 1")   # escaneo diario de Gmail/Drive (Pro): activo y
    add_col(c, "clientes", "google_scan_hora", "INTEGER DEFAULT 7")
    add_col(c, "clientes", "google_scan_minuto", "INTEGER DEFAULT 0")   # minuto del escaneo diario (múltiplo de 15)
    add_col(c, "clientes", "google_scan_horas", "TEXT")   # varias horas al día: «07:00,19:00» (si falta, hora:minuto de arriba)
    add_col(c, "clientes", "aviso_email", "INTEGER DEFAULT 1")   # correo al usuario tras cada escaneo automático con facturas nuevas
    c.execute("""CREATE TABLE IF NOT EXISTS avisos (id TEXT PRIMARY KEY, cliente_id INTEGER NOT NULL, ts REAL NOT NULL, tipo TEXT NOT NULL,
        titulo TEXT NOT NULL, texto TEXT, enlace TEXT, leido INTEGER NOT NULL DEFAULT 0)""")   # avisos para el usuario en la app (core.avisos)
    add_col(c, "avisos", "cuentas", "TEXT")   # JSON {"ingreso","gasto","revisar"}: el aviso emergente de facturas nuevas los muestra
    c.execute("""CREATE TABLE IF NOT EXISTS avisos_envio (cliente_id INTEGER NOT NULL, tipo TEXT NOT NULL, clave TEXT NOT NULL, ts REAL,
        PRIMARY KEY (cliente_id, tipo, clave))""")   # un envío por cuenta, tipo y clave (suscripción + fin de periodo): no se repite el webhook
    if {r[1] for r in c.execute("PRAGMA table_info(subscriptions)")}:
        add_col(c, "subscriptions", "importe_cent", "INTEGER")   # céntimos con IVA del precio de Stripe (recordatorio de renovación)
    add_col(c, "clientes", "direccion", "TEXT")   # datos fiscales (PATCH /v1/me/fiscal)
    add_col(c, "clientes", "actividad", "TEXT")     # a qué hora (Europe/Madrid, 0-23)   # 'general' | 'exento' (API v1: Account.vatRegime)
    add_col(c, "imap_cuentas", "tipo", "TEXT NOT NULL DEFAULT 'imap'")   # 'imap' (contraseña de aplicación) | 'microsoft' (Graph)
    add_col(c, "imap_carpetas", "delta", "TEXT")   # Microsoft Graph: enlace delta/next de la carpeta (sustituye al UID)
    c.execute("""CREATE TABLE IF NOT EXISTS reglas_proveedor (
        cliente_id INTEGER NOT NULL REFERENCES clientes(id), emisor_nif TEXT NOT NULL, emisor_nombre TEXT,
        decision TEXT NOT NULL, ts REAL, PRIMARY KEY (cliente_id, emisor_nif))""")   # tickets sin NIF: 'negocio' | 'personal'
    c.execute("""CREATE TABLE IF NOT EXISTS reglas_aprendidas (
        cliente_id INTEGER NOT NULL REFERENCES clientes(id), clave TEXT NOT NULL, id TEXT NOT NULL, nif TEXT, nombre TEXT,
        tipo TEXT NOT NULL, categoria TEXT, ts REAL, usos INTEGER DEFAULT 0, PRIMARY KEY (cliente_id, clave))""")
    # aprendidas de las correcciones del usuario (core.reglas): por NIF de la otra parte o, sin NIF, por su nombre normalizado
    from core.ia_documentos import FICHERO_REMITENTE, INDICES, REMITENTES, TABLA
    c.execute(TABLA)   # coste de la IA por documento (core.ia_documentos)
    for i in INDICES: c.execute(i)
    c.execute(REMITENTES)   # remitente que solo manda no-facturas (3 veces → se salta sin IA)
    c.execute(FICHERO_REMITENTE)
    # Lo que el usuario marca como apartado para impuestos (GET/PUT /v1/taxes/set-aside). year/q = trimestre.
    c.execute("""CREATE TABLE IF NOT EXISTS apartado (
        cliente_id INTEGER NOT NULL, year INTEGER NOT NULL, q INTEGER NOT NULL,
        amount REAL NOT NULL DEFAULT 0, updated_at TEXT,
        PRIMARY KEY (cliente_id, year, q))""")
    add_col(c, "apartado", "amount", "REAL")
    add_col(c, "apartado", "updated_at", "TEXT")
    c.execute("""CREATE TABLE IF NOT EXISTS gestor_enlaces (
        cliente_id INTEGER PRIMARY KEY, token TEXT NOT NULL, creado TEXT NOT NULL, caduca TEXT NOT NULL, revocado TEXT)""")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_gestor_token ON gestor_enlaces (token)")
    c.execute("""CREATE TABLE IF NOT EXISTS gestor_visitas (
        id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL, ts TEXT NOT NULL, que TEXT NOT NULL, ip TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS deducible_reglas (
        id INTEGER PRIMARY KEY, categoria TEXT NOT NULL, nivel TEXT NOT NULL, motivo TEXT NOT NULL,
        palabras TEXT NOT NULL, orden INTEGER NOT NULL DEFAULT 0, activa INTEGER NOT NULL DEFAULT 1)""")
    from core.deducible import sembrar
    sembrar(c)   # solo las categorías que falten: editar una fila no pide un despliegue
    # Facturas emitidas cobradas (core.banco): por el extracto del banco o a mano. Sin fila = pendiente.
    c.execute("""CREATE TABLE IF NOT EXISTS cobros (
        cliente_id INTEGER NOT NULL, factura_id BIGINT NOT NULL, fecha TEXT, origen TEXT,
        PRIMARY KEY (cliente_id, factura_id))""")
    # Aviso público de la calculadora del 303/130 (doble opt-in). Sin SET de sesión: el pooler de Neon.
    c.execute("""CREATE TABLE IF NOT EXISTS recordatorios_plazo (
        email TEXT PRIMARY KEY, created TEXT NOT NULL, confirmed TEXT, token TEXT NOT NULL, unsubscribed TEXT)""")
    c.execute("""CREATE TABLE IF NOT EXISTS recordatorios_plazo_envios (
        email TEXT NOT NULL, plazo TEXT NOT NULL, enviado TEXT NOT NULL, PRIMARY KEY (email, plazo))""")
    c.commit()
    if isinstance(c, PgConn):
        c.ddl_lock_timeout = None
        _SCHEMA_OK.add(c._url)
    return c
