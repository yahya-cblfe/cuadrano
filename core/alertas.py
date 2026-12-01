"""Avisos al administrador por correo (ALERTA_EMAIL, por defecto soporte@cuadrano.com, que se reenvía al Gmail del dueño)
cuando una cuenta gasta IA de forma anormal: más de UMBRAL_DIA_EUR en un día, más del PCT_MES del presupuesto del mes, o
el tope de llamadas por hora (señal de bucle o abuso). Cada aviso, como mucho una vez al día por cuenta y tipo (tabla
alertas). Nunca bloquea ni rompe la llamada a la IA: el correo sale en un hilo y cualquier fallo se registra y ya."""
import logging
import os
import threading
import time
from datetime import datetime, timezone

log = logging.getLogger("alertas")
UMBRAL_DIA_EUR = float(os.getenv("ALERTA_IA_DIA_EUR") or 1.0)
PCT_MES = 0.8


def destino() -> str:
    return os.getenv("ALERTA_EMAIL") or "soporte@cuadrano.com"


def _hoy() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


_LISTAS: set = set()   # conexiones (BD) donde ya se crearon las tablas en este proceso: sin DDL en cada llamada a la IA


def tabla(c) -> None:
    marca = getattr(c, "_url", None) or os.getenv("FACTURAS_DB") or "local"
    if marca in _LISTAS: return
    c.execute("CREATE TABLE IF NOT EXISTS alertas (cliente_id INTEGER NOT NULL, dia TEXT NOT NULL, tipo TEXT NOT NULL, ts REAL, "
              "PRIMARY KEY (cliente_id, dia, tipo))")
    c.execute("CREATE TABLE IF NOT EXISTS ia_dia (cliente_id INTEGER NOT NULL, dia TEXT NOT NULL, llamadas INTEGER NOT NULL DEFAULT 0, "
              "coste REAL NOT NULL DEFAULT 0, PRIMARY KEY (cliente_id, dia))")
    _LISTAS.add(marca)


def _quien(c, cid: int) -> str:
    try:
        r = c.execute("SELECT email, plan FROM usuarios WHERE cliente_id=? LIMIT 1", (int(cid),)).fetchone()
        return f"{r[0]} (plan {r[1]})" if r else "sin usuario"
    except Exception:  # noqa: BLE001
        return "?"


def avisar(c, cid: int, tipo: str, asunto: str, texto: str) -> bool:
    """Envía el aviso si hoy no se ha enviado ya ese tipo para esa cuenta. Devuelve True si lo envía. No hace commit."""
    dia = _hoy()
    if c.execute("SELECT 1 FROM alertas WHERE cliente_id=? AND dia=? AND tipo=?", (int(cid), dia, tipo)).fetchone(): return False
    c.execute("INSERT INTO alertas (cliente_id, dia, tipo, ts) VALUES (?,?,?,?)", (int(cid), dia, tipo, time.time()))
    cuerpo = f"Cuenta {cid}: {_quien(c, cid)}\n\n{texto}\n\nAviso automático de Cuadrano (core.alertas). Como mucho uno al día por cuenta y tipo."

    def enviar():
        try:
            from core import mailer
            if not mailer.enviar(destino(), "[Cuadrano] " + asunto, cuerpo): log.warning("alerta no enviada (correo): %s", asunto)
        except Exception as e:  # noqa: BLE001
            log.warning("alerta no enviada: %s", type(e).__name__)
    log.warning("ALERTA %s cuenta %s: %s", tipo, cid, asunto)
    if os.getenv("FACTURAS_TESTING") == "1": enviar()   # en pruebas, en el acto (y con mailer simulado)
    else: threading.Thread(target=enviar, daemon=True, name="alerta").start()
    return True


def tras_llamada(c, cid: int, gasto: float, coste_mes: float, presupuesto: float) -> None:
    """Después de cada llamada a la IA (core.ia_limites.registrar): gasto del día y avisos. No hace commit."""
    tabla(c)
    dia = _hoy()
    if not c.execute("SELECT 1 FROM ia_dia WHERE cliente_id=? AND dia=?", (int(cid), dia)).fetchone():
        c.execute("INSERT INTO ia_dia (cliente_id, dia) VALUES (?,?)", (int(cid), dia))
    c.execute("UPDATE ia_dia SET llamadas=llamadas+1, coste=coste+? WHERE cliente_id=? AND dia=?", (float(gasto), int(cid), dia))
    hoy = c.execute("SELECT llamadas, coste FROM ia_dia WHERE cliente_id=? AND dia=?", (int(cid), dia)).fetchone()
    if hoy and float(hoy[1]) >= UMBRAL_DIA_EUR:
        avisar(c, cid, "ia_dia", f"Gasto de IA alto hoy: {float(hoy[1]):.2f} €",
               f"Hoy lleva {int(hoy[0])} llamadas a la IA y {float(hoy[1]):.2f} € (umbral {UMBRAL_DIA_EUR:.2f} €/día).\n"
               f"Este mes: {coste_mes:.2f} € de {presupuesto:.2f} €.")
    if presupuesto > 0 and coste_mes >= PCT_MES * presupuesto:
        avisar(c, cid, "ia_mes", f"Cerca del tope de IA del mes: {coste_mes:.2f} € de {presupuesto:.2f} €",
               f"La cuenta ha gastado {coste_mes:.2f} € de IA este mes ({100 * coste_mes / presupuesto:.0f} % de su tope). "
               "Al llegar al 100 % deja de leer facturas hasta el mes que viene.")


def tope_hora(c, cid: int, llamadas: int, maximo: int) -> None:
    """La cuenta ha llegado al tope de llamadas por hora (posible bucle o abuso). No hace commit."""
    tabla(c)
    avisar(c, cid, "ia_hora", f"Tope de llamadas por hora alcanzado ({llamadas}/{maximo})",
           f"La cuenta ha hecho {llamadas} llamadas a la IA en la última hora (tope {maximo}). Las siguientes se aplazan. "
           "Si se repite, mira qué está subiendo o escaneando.")
