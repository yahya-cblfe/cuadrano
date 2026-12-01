"""Ata cada state OAuth (Google login, Gmail/Drive, Microsoft) al navegador que empezó el flujo (anti login-CSRF).

El state vive en la BD porque la sesión de Streamlit no sobrevive a la redirección; por sí solo no prueba que quien
vuelve con ?code=&state= sea el mismo navegador que lo pidió. Al crear la URL se guarda el SHA-256 de un valor aleatorio
por navegador (cookie cq_oauth, ui.session.navegador_oauth); a la vuelta tiene que llegar la misma cookie. Un atacante
no puede poner cookies en app.cuadrano.com desde otro sitio, así que su enlace de vuelta no vale en el navegador de otro."""
import hashlib, hmac, time

TTL = 3600
_SCHEMA = "CREATE TABLE IF NOT EXISTS oauth_navegador (state TEXT PRIMARY KEY, nav_hash TEXT NOT NULL, creado REAL NOT NULL)"


def _h(v: str) -> str:
    return hashlib.sha256(("nav:" + (v or "")).encode()).hexdigest()


def _tabla(con) -> None:
    from core import esquema
    if not esquema.LISTO: con.execute(_SCHEMA)   # la API la crea al arrancar (core.esquema): sin DDL en las peticiones


def vincular(con, state: str, navegador: str | None) -> None:
    """Guarda el navegador de este state (sin navegador no se guarda nada y la vuelta se rechazará)."""
    _tabla(con)
    con.execute("DELETE FROM oauth_navegador WHERE creado<?", (time.time() - TTL,))
    if navegador:
        con.execute("INSERT INTO oauth_navegador (state, nav_hash, creado) VALUES (?,?,?)", (state, _h(navegador), time.time()))
    con.commit()


def comprobar(con, state: str, navegador: str | None) -> bool:
    """¿Vuelve el mismo navegador que pidió este state? Un solo uso: la fila se borra siempre."""
    _tabla(con)
    r = con.execute("SELECT nav_hash, creado FROM oauth_navegador WHERE state=?", (state or "",)).fetchone()
    con.execute("DELETE FROM oauth_navegador WHERE state=?", (state or "",)); con.commit()
    if not r or not navegador or time.time() - float(r[1]) > TTL: return False
    return hmac.compare_digest(r[0], _h(navegador))
