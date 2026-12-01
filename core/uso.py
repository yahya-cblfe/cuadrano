"""Contadores de uso del mes por NIF/CIF y no por cuenta: borrar la cuenta y volver a darse de alta con el mismo NIF no
reinicia los límites (facturas leídas, subidas, gasto de IA). Al cambiar el NIF, lo gastado en el mes pasa al nuevo.

La clave es un hash del NIF (el NIF no se guarda en claro aquí) y la fila sigue tras borrar la cuenta, solo con los
contadores mensuales, para prevenir abusos (interés legítimo); las de meses pasados se borran solas. Sin NIF todavía, la
clave es la cuenta. Quien usa estos contadores (pipeline, ia_limites, core.subidas) toma el mayor entre este y el suyo de
siempre por cuenta, así nadie empieza de cero a mitad de mes al desplegar esto."""
import hashlib
import os
import time

CAMPOS = ("facturas", "subidas", "ia_llamadas", "ia_coste", "escaneos")   # escaneos: por semana (mes = "2026-W43")
_COLS = set()


def _tabla(c) -> None:
    from core import esquema
    if esquema.LISTO: return   # ya creada al arrancar (core.esquema)
    c.execute("CREATE TABLE IF NOT EXISTS uso_mes (clave TEXT NOT NULL, mes TEXT NOT NULL, facturas INTEGER NOT NULL DEFAULT 0, "
              "subidas INTEGER NOT NULL DEFAULT 0, ia_llamadas INTEGER NOT NULL DEFAULT 0, ia_coste REAL NOT NULL DEFAULT 0, "
              "escaneos INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (clave, mes))")
    if "escaneos" not in _COLS:   # BD de antes: la columna se añade una vez por proceso
        from core.db import add_col
        add_col(c, "uso_mes", "escaneos", "INTEGER NOT NULL DEFAULT 0"); _COLS.add("escaneos")


def clave_nif(nif: str | None) -> str | None:
    from core.nif import normalizar
    n = normalizar(nif)
    return "nif:" + hashlib.sha256(("cuadrano-uso:" + n).encode()).hexdigest()[:40] if n else None


def clave(c, cid: int) -> str:
    r = c.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone()
    return clave_nif((r or [None])[0]) or f"cid:{int(cid)}"


def leer(c, cid: int, mes: str) -> dict:
    _tabla(c)
    r = c.execute(f"SELECT {', '.join(CAMPOS)} FROM uso_mes WHERE clave=? AND mes=?", (clave(c, cid), mes)).fetchone()
    return dict(zip(CAMPOS, r)) if r else dict.fromkeys(CAMPOS, 0)


def sumar(c, cid: int, mes: str, **inc) -> None:
    """Suma a los contadores del mes de la clave del cliente (facturas=1, subidas=n, ia_llamadas=1, ia_coste=€)."""
    _tabla(c)
    k = clave(c, cid)
    if not c.execute("SELECT 1 FROM uso_mes WHERE clave=? AND mes=?", (k, mes)).fetchone():
        c.execute("INSERT INTO uso_mes (clave, mes) VALUES (?,?)", (k, mes))
    c.execute(f"UPDATE uso_mes SET {', '.join(f'{x}={x}+?' for x in inc)} WHERE clave=? AND mes=?", (*inc.values(), k, mes))
    c.execute("DELETE FROM uso_mes WHERE mes<?", (time.strftime("%Y-%m", time.gmtime(time.time() - 62 * 86400)),))   # solo este mes y el anterior
    c.commit()


PRUEBA_DIAS = 14


def _tabla_prueba(c) -> None:
    from core import esquema
    if esquema.LISTO: return
    c.execute("CREATE TABLE IF NOT EXISTS pruebas_pro (clave TEXT PRIMARY KEY, inicio REAL NOT NULL)")


def empezar_prueba(c, cid: int) -> None:
    """Prueba de Pro de 14 días: una sola vez por NIF/CIF (la fila queda aunque se borre la cuenta). Sin NIF, nada."""
    k = clave(c, cid)
    if not k.startswith("nif:"): return
    _tabla_prueba(c)
    if not c.execute("SELECT 1 FROM pruebas_pro WHERE clave=?", (k,)).fetchone():
        c.execute("INSERT INTO pruebas_pro (clave, inicio) VALUES (?,?)", (k, time.time())); c.commit()


def marcar_prueba_usada(c, cid: int) -> None:
    """El NIF ya gastó su única prueba (Stripe, al pasar la suscripción a trialing). No abre los 14 días locales:
    si no había fila, se anota como ya terminada para que Checkout no vuelva a poner trial_period_days. Si ya había
    una prueba sin tarjeta en curso, no se toca (sigue hasta su fin)."""
    k = clave(c, cid)
    if not k.startswith("nif:"): return
    _tabla_prueba(c)
    if c.execute("SELECT 1 FROM pruebas_pro WHERE clave=?", (k,)).fetchone(): return
    c.execute("INSERT INTO pruebas_pro (clave, inicio) VALUES (?,?)", (k, 0)); c.commit()


def prueba_sin_tarjeta() -> bool:
    """¿Empieza sola la prueba de 14 días al poner el NIF? No en producción (Cloud Run: K_SERVICE); sí en local y pruebas."""
    v = os.getenv("PRUEBA_SIN_TARJETA")
    return v == "1" if v in ("0", "1") else not os.getenv("K_SERVICE")


def empezar_prueba_si_toca(c, cid: int) -> None:
    """Cuentas Gratis de antes con NIF válido y sin suscripción de pago: la prueba empieza al abrir la app (GET /me), si
    ese NIF nunca la tuvo. Nunca a Pro ni a quien paga. Desde 2026-10-26 apagada en Cloud Run (la prueba pasa a ser con
    tarjeta, en el pago de Stripe; las ya empezadas siguen hasta su fin); PRUEBA_SIN_TARJETA=1/0 la fuerza."""
    if not prueba_sin_tarjeta(): return
    from core.nif import valido
    try:
        r = c.execute("SELECT cl.nif, u.plan, u.stripe_status FROM clientes cl JOIN usuarios u ON u.cliente_id=cl.id WHERE cl.id=?",
                      (int(cid),)).fetchone()
    except Exception: return  # noqa: BLE001  (sin tabla usuarios: CLI/tests)
    if not r or not valido(r[0]) or (r[1] or "free").lower() != "free" or r[2] in ("active", "trialing", "past_due"): return
    empezar_prueba(c, cid)


def prueba(c, cid: int) -> dict:
    """{'active', 'endsAt' (ISO UTC o None), 'used'} de la prueba de Pro del NIF del cliente."""
    _tabla_prueba(c)
    r = c.execute("SELECT inicio FROM pruebas_pro WHERE clave=?", (clave(c, cid),)).fetchone()
    if not r: return {"active": False, "endsAt": None, "used": False}
    fin = float(r[0]) + PRUEBA_DIAS * 86400
    return {"active": time.time() < fin, "endsAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fin)), "used": True}


def en_prueba(c, cid: int) -> bool:
    try: return prueba(c, cid)["active"]
    except Exception: return False  # noqa: BLE001  (sin tabla clientes: CLI/tests)


ESCANEOS_SEMANA_FREE = 1   # plan Gratis: «Escanear ahora» una vez por semana


def semana() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    y, w, _ = datetime.now(ZoneInfo("Europe/Madrid")).isocalendar()
    return f"{y}-W{w:02d}"


def gastar_escaneo(c, cid: int) -> bool:
    """Cuenta un escaneo manual de esta semana (por NIF). False, sin contar, si el plan Gratis ya gastó los suyos."""
    from core.ia_limites import _plan
    if _plan(c, cid) == "free" and leer(c, cid, semana())["escaneos"] >= ESCANEOS_SEMANA_FREE: return False
    sumar(c, cid, semana(), escaneos=1)
    return True


def traspasar(c, cid: int, clave_vieja: str) -> None:
    """Tras cambiar el NIF del cliente: lo gastado con la clave vieja (este mes y el anterior) se suma a la nueva."""
    _tabla(c)
    nueva = clave(c, cid)
    if not clave_vieja or clave_vieja == nueva: return
    for r in c.execute(f"SELECT mes, {', '.join(CAMPOS)} FROM uso_mes WHERE clave=?", (clave_vieja,)).fetchall():
        sumar(c, cid, r[0], **dict(zip(CAMPOS, r[1:])))
