"""Esquema de la BD una sola vez al arrancar la API, antes de servir: los CREATE/ALTER (add_col) dentro de las peticiones
chocaban entre instancias en Postgres (DeadlockDetected en /v1/summary y /v1/invoices tras un despliegue). En Postgres va
bajo pg_advisory_lock con una clave fija, así dos instancias que arrancan a la vez migran una detrás de otra. Con LISTO,
las funciones que antes creaban sus tablas al vuelo (uso, pruebas, facturas_uso, suscripciones, usuarios) ya no tocan el
esquema durante las peticiones. SQLite no necesita cerrojo."""
import os

LISTO = False
CLAVE_LOCK = 4_242_017_001   # pg_advisory_lock: fija, solo para migraciones de Cuadrano


def preparar(db: str | None = None) -> None:
    global LISTO
    import config
    from core import auth, billing, pipeline, uso
    from core import db as _db
    ruta = db or os.environ.get("FACTURAS_DB") or config.DB_PATH
    for intento in range(REINTENTOS):   # una tabla ocupada (lock_timeout en core.db.init_db): se espera y se vuelve a intentar
        try:
            _preparar(ruta); break
        except Exception as e:  # noqa: BLE001
            if not _db.cerrojo_ocupado(e) or intento == REINTENTOS - 1: raise
            import logging, time
            logging.getLogger("esquema").warning("migración: tabla ocupada por otra conexión, reintento %s de %s", intento + 1, REINTENTOS)
            time.sleep(5)
    LISTO = True


REINTENTOS = 12   # 12 x (8 s de lock_timeout + 5 s) < 4 min de la comprobación de arranque de Cloud Run


def _preparar(ruta: str) -> None:
    from core import auth, billing, pipeline, uso
    from core import db as _db
    c = _db.connect(ruta, timeout=60)
    pg = isinstance(c, _db.PgConn)
    try:
        if pg: c.execute("SELECT pg_advisory_lock(?)", (CLAVE_LOCK,))
        if pg: c.ddl_lock_timeout = _db.LOCK_TIMEOUT   # cada CREATE/ALTER con SET LOCAL lock_timeout (core.db.PgConn)
        try:
            _db.init_db(c)
            if pg: c.ddl_lock_timeout = _db.LOCK_TIMEOUT   # init_db lo quita al acabar: el resto, también con tope
            auth.init_db(ruta)
            auth.columnas(c)
            c.execute(auth._SES_SCHEMA)   # sesiones: antes se creaba en cada petición (core.auth._ses_con)
            from core import fiscal
            fiscal.tabla(c)   # códigos para cambiar NIF/nombre y fecha del último cambio
            billing.esquema(c)
            uso._tabla(c); uso._tabla_prueba(c); pipeline._tabla_uso(c)
            from core import google_login, google_oauth
            google_login._states(c)
            google_oauth.tabla_plazas(c); google_oauth.heredar_tokens(c)   # plazas de Gmail/Drive: las ya conectadas cuentan
            from core import escaneo
            escaneo.tabla(c)
            from core import no_detectadas, recurrentes
            no_detectadas.tabla(c); recurrentes.tabla(c)
            c.execute(auth.FALLOS_SCHEMA)   # límites de intentos (login, códigos, 2FA, IMAP): antes en cada petición
            from core import oauth_nav
            c.execute(oauth_nav._SCHEMA)    # state OAuth atado al navegador
            from core import subidas
            c.execute(subidas._SCHEMA)      # subidas a mano (límites por mes y hora)
            c.commit()
        except Exception:
            c.rollback(); raise
        finally:
            if pg: c.execute("SELECT pg_advisory_unlock(?)", (CLAVE_LOCK,)); c.commit()
    finally:
        c.close()
