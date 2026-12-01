"""Aviso público «antes del próximo plazo» de la calculadora del 303 y el 130.

Doble opt-in: el correo solo entra en el envío de la hora (integrations.sync_server) después de
confirmar. Un correo, 7 días antes de cada plazo, y un enlace de baja en cada mensaje.
La tabla la crea core.db.init_db (sin SET de sesión: el pooler de Neon). El token solo sirve
para confirmar o darse de baja de este aviso."""
import logging
import os
import re
from datetime import date, datetime, timezone
from urllib.parse import quote

import config

log = logging.getLogger("recordatorio_plazo")
MAX_POR_IP, MAX_POR_EMAIL, VENTANA = 5, 3, 3600   # por hora, como el alta (core.auth.MAX_REGISTROS_IP)
_EMAIL = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+$")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
ORDINALES = ("", "primer", "segundo", "tercer", "cuarto")


def _con(db):
    from core.db import connect
    return connect(db or os.environ.get("FACTURAS_DB"))


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _contar(c, clave: str, desde: float) -> int:
    return c.execute("SELECT COUNT(*) FROM login_fallos WHERE clave=? AND ts>=?", (clave, desde)).fetchone()[0]


def _limites(c, email: str, ip: str | None, ahora: float) -> None:
    """Misma tabla que los intentos de acceso (login_fallos), creada aquí si aún no existe, como en core.auth."""
    c.execute("CREATE TABLE IF NOT EXISTS login_fallos (clave TEXT NOT NULL, ts REAL NOT NULL)")
    if ip and _contar(c, "rp:" + ip, ahora - VENTANA) >= MAX_POR_IP:
        raise ValueError("rate")
    if _contar(c, "rpe:" + email, ahora - VENTANA) >= MAX_POR_EMAIL:
        raise ValueError("rate")
    for k in (["rpe:" + email] + (["rp:" + ip] if ip else [])):
        c.execute("INSERT INTO login_fallos (clave, ts) VALUES (?,?)", (k, ahora))


def _enlace(accion: str, token: str) -> str:
    return f"{config.api_public_url()}/recordatorio-plazo/{accion}?token={quote(token, safe='')}"


def solicitar(email: str, ip: str | None, consentimiento: bool, db: str | None = None) -> str:
    """Apunta el correo y manda la confirmación. Devuelve 'pendiente' o 'ya_confirmado'.
    ValueError: 'consent', 'email', 'rate' o 'mail'."""
    import secrets
    import time
    from core.auth import _validar_correo
    if consentimiento is not True:
        raise ValueError("consent")
    email = (email or "").strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        raise ValueError("email")
    try:
        _validar_correo(email)
    except ValueError:
        raise ValueError("email") from None
    ahora = time.time()
    tok = secrets.token_urlsafe(32)
    c = _con(db)
    enviar = False
    try:
        _limites(c, email, ip, ahora)
        row = c.execute("SELECT confirmed, unsubscribed FROM recordatorios_plazo WHERE email=?", (email,)).fetchone()
        if row and row[0] and not row[1]:
            c.commit()
            return "ya_confirmado"
        ahora_iso = _ahora()
        if row is None:
            c.execute("INSERT INTO recordatorios_plazo (email, created, confirmed, token, unsubscribed) VALUES (?,?,?,?,?)",
                      (email, ahora_iso, None, tok, None))
        else:
            c.execute("UPDATE recordatorios_plazo SET token=?, confirmed=NULL, unsubscribed=NULL WHERE email=?", (tok, email))
        c.commit()
        enviar = True
    finally:
        c.close()
    if enviar and not _mandar_confirmacion(email, tok):
        raise ValueError("mail")
    return "pendiente"


def _mandar_confirmacion(email: str, token: str) -> bool:
    from core import mailer
    alta = _enlace("confirmar", token)
    baja = _enlace("baja", token)
    texto = ("Hola,\n\n"
             "Has pedido que te avisemos 7 días antes de cada plazo del modelo 303 y el 130.\n\n"
             f"Confirma el aviso con este enlace:\n{alta}\n\n"
             "Si no has sido tú, ignora este correo o date de baja con un clic:\n"
             f"{baja}\n\n"
             "Solo guardamos tu correo para estos avisos. Puedes borrarlo cuando quieras desde el enlace de baja.\n\n"
             "Cuadrano")
    try:
        return bool(mailer.enviar(email, "Confirma el aviso de plazos de Cuadrano", texto))
    except Exception as e:  # noqa: BLE001
        log.warning("confirmación no enviada: %s", type(e).__name__)
        return False


def _por_token(token: str, db: str | None):
    token = (token or "").strip()
    if not token or len(token) > 200:
        return None
    c = _con(db)
    try:
        return c, c.execute("SELECT email, confirmed, unsubscribed FROM recordatorios_plazo WHERE token=?", (token,)).fetchone()
    except Exception:
        c.close()
        raise


def confirmar(token: str, db: str | None = None) -> bool:
    """Marca el correo como confirmado. False si el token no existe o está de baja."""
    got = _por_token(token, db)
    if not got:
        return False
    c, row = got
    try:
        if not row or row[2]:
            return False
        if not row[1]:
            c.execute("UPDATE recordatorios_plazo SET confirmed=? WHERE email=?", (_ahora(), row[0]))
            c.commit()
        return True
    finally:
        c.close()


def baja(token: str, db: str | None = None) -> bool:
    """Baja con un clic. False si el token no existe."""
    got = _por_token(token, db)
    if not got:
        return False
    c, row = got
    try:
        if not row:
            return False
        if not row[2]:
            c.execute("UPDATE recordatorios_plazo SET unsubscribed=? WHERE email=?", (_ahora(), row[0]))
            c.commit()
        return True
    finally:
        c.close()


def _fecha(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def _vecinos(dia: date):
    y, q = dia.year, (dia.month - 1) // 3 + 1
    prev = (y - 1, 4) if q == 1 else (y, q - 1)
    nxt = (y + 1, 1) if q == 4 else (y, q + 1)
    return [prev, (y, q), nxt]


def avisar(c, hoy: date | None = None) -> int:
    """Un correo a cada dirección confirmada y no dada de baja, 7 días antes de un plazo, una sola vez.
    Devuelve cuántos se han enviado. Un fallo de un correo no para el resto."""
    from core.plazos import hoy_madrid
    from core.datos import plazo
    dia = hoy_madrid(hoy)
    objetivos = []
    for y, q in _vecinos(dia):
        limite = plazo(y, q)
        if (limite - dia).days == 7:
            objetivos.append((y, q, limite))
    if not objetivos:
        return 0
    filas = c.execute("SELECT email, token FROM recordatorios_plazo WHERE confirmed IS NOT NULL AND unsubscribed IS NULL").fetchall()
    n = 0
    from core import mailer
    for email, token in filas:
        for y, q, limite in objetivos:
            clave = limite.isoformat()
            if c.execute("SELECT 1 FROM recordatorios_plazo_envios WHERE email=? AND plazo=?", (email, clave)).fetchone():
                continue
            baja_url = _enlace("baja", token)
            texto = ("Hola,\n\n"
                     f"El plazo para presentar el modelo 303 y el 130 del {ORDINALES[q]} trimestre de {y} "
                     f"termina el {_fecha(limite)}.\n\n"
                     "Es un aviso orientativo. Si el último día cae en sábado o domingo, pasa al lunes. "
                     "Los festivos nacionales no se mueven en este cálculo.\n\n"
                     "Calculadora: https://cuadrano.com/herramientas/calculadora-modelo-303-130\n\n"
                     "Si no quieres más avisos, date de baja con un clic:\n"
                     f"{baja_url}\n\n"
                     "Cuadrano")
            try:
                ok = mailer.enviar(email, f"El plazo del 303 y del 130 termina el {_fecha(limite)}", texto)
            except Exception as e:  # noqa: BLE001
                log.warning("aviso de plazo no enviado: %s", type(e).__name__)
                ok = False
            if not ok:
                continue
            c.execute("INSERT INTO recordatorios_plazo_envios (email, plazo, enviado) VALUES (?,?,?)", (email, clave, _ahora()))
            c.commit()
            n += 1
    return n
