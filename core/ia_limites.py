"""Límites de coste y uso de la IA por cuenta (cliente) y mes, aplicados en el único punto de llamada (core.llm.extraer).

- Presupuesto mensual en euros por plan (Gratis 1 €, Pro 6 €, Premium 12 €): se calcula con los tokens reales que devuelve
  Gemini (entrada + salida + razonamiento) a tarifas configurables y algo pesimistas, para cortar antes y no después.
- Tope de llamadas por hora por plan, contra abusos (subidas masivas, bucles).
Las llamadas sin cuenta asociada (scripts, tests) no se limitan. Ollama en local cuenta llamadas pero coste 0."""
import contextvars
import os
import time
from contextlib import contextmanager

PRESUPUESTO_EUR = {"free": 1.00, "pro": 6.00, "premium": 12.00}   # techo de seguridad: 1.000 facturas/mes de Pro cuestan ~2 €
LLAMADAS_HORA = {"free": 40, "pro": 300, "premium": 600}
cliente_actual: contextvars.ContextVar = contextvars.ContextVar("cliente_ia", default=None)


class LimiteIA(Exception):
    """La cuenta ha llegado a su límite de IA (mes o última hora). El mensaje es para el usuario."""


def tarifas() -> tuple[float, float]:
    """(€ por millón de tokens de entrada, € por millón de salida). Env IA_EUR_MTOK_IN / IA_EUR_MTOK_OUT."""
    return float(os.getenv("IA_EUR_MTOK_IN") or 0.50), float(os.getenv("IA_EUR_MTOK_OUT") or 3.00)


def coste(tok_in: int, tok_out: int) -> float:
    a, b = tarifas()
    return (tok_in * a + tok_out * b) / 1_000_000


@contextmanager
def para(cid):
    """with para(cid): todas las llamadas a la IA dentro cuentan para esa cuenta."""
    tok = cliente_actual.set(int(cid) if cid is not None else None)
    try:
        yield
    finally:
        cliente_actual.reset(tok)


def _con():
    from core.pipeline import db
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS ia_uso (cliente_id INTEGER NOT NULL, mes TEXT NOT NULL, llamadas INTEGER NOT NULL DEFAULT 0, "
              "tok_in INTEGER NOT NULL DEFAULT 0, tok_out INTEGER NOT NULL DEFAULT 0, coste REAL NOT NULL DEFAULT 0, PRIMARY KEY (cliente_id, mes))")
    c.execute("CREATE TABLE IF NOT EXISTS ia_llamadas (cliente_id INTEGER NOT NULL, ts REAL NOT NULL)")
    return c


def _mes() -> str:
    return time.strftime("%Y-%m")


def _por_nif(c, cid: int) -> dict:
    from core import uso
    return uso.leer(c, cid, _mes())


def _plan(c, cid: int) -> str:
    try:
        r = c.execute("SELECT plan FROM usuarios WHERE cliente_id=? ORDER BY CASE plan WHEN 'premium' THEN 0 WHEN 'pro' THEN 1 ELSE 2 END LIMIT 1",
                      (int(cid),)).fetchone()
    except Exception:  # noqa: BLE001  (sin tabla usuarios: CLI/tests)
        return "free"
    plan = r[0] if r and r[0] in PRESUPUESTO_EUR else "free"
    from core import uso
    return "pro" if plan == "free" and "pro" in PRESUPUESTO_EUR and uso.en_prueba(c, cid) else plan   # prueba de Pro


def uso(cid: int) -> dict:
    """Para la UI: {'plan', 'llamadas', 'coste', 'presupuesto', 'pct'} del mes en curso."""
    c = _con()
    try:
        plan = _plan(c, cid)
        r = c.execute("SELECT llamadas, coste FROM ia_uso WHERE cliente_id=? AND mes=?", (int(cid), _mes())).fetchone()
        n = _por_nif(c, cid)
    finally:
        c.close()
    llam, gasto = (int(r[0]), float(r[1])) if r else (0, 0.0)
    llam, gasto = max(llam, int(n["ia_llamadas"])), max(gasto, float(n["ia_coste"]))
    pres = PRESUPUESTO_EUR[plan]
    return {"plan": plan, "llamadas": llam, "coste": gasto, "presupuesto": pres, "pct": min(100, round(100 * gasto / pres)) if pres else 100}


def comprobar(cid: int) -> None:
    """Antes de cada llamada: LimiteIA si la cuenta agotó el presupuesto del mes o el tope de la última hora."""
    c = _con()
    try:
        plan = _plan(c, cid)
        r = c.execute("SELECT coste FROM ia_uso WHERE cliente_id=? AND mes=?", (int(cid), _mes())).fetchone()
        if max(float(r[0]) if r else 0.0, float(_por_nif(c, cid)["ia_coste"])) >= PRESUPUESTO_EUR[plan]:
            raise LimiteIA("Has llegado al límite de lectura con IA de este mes" + (": pasa a Pro para seguir." if plan == "free" else "."))
        desde = time.time() - 3600
        c.execute("DELETE FROM ia_llamadas WHERE ts<?", (desde,))
        n = c.execute("SELECT COUNT(*) FROM ia_llamadas WHERE cliente_id=? AND ts>=?", (int(cid), desde)).fetchone()[0]
        c.commit()
        if n >= LLAMADAS_HORA[plan]:
            try:
                from core import alertas
                alertas.tope_hora(c, cid, n, LLAMADAS_HORA[plan]); c.commit()
            except Exception: c.rollback()  # noqa: BLE001  (el aviso nunca impide el límite)
            raise LimiteIA("Demasiados documentos en la última hora. El resto se leerá un poco más tarde.")
    finally:
        c.close()


LLAMADAS_PROCESO: dict = {}   # cid -> [llamadas, coste] desde que arrancó el proceso: el escaneo resta antes/después (su coste)


def registrar(cid: int, tok_in: int, tok_out: int) -> None:
    """Después de cada llamada: suma tokens y coste del mes y apunta la llamada para el tope por hora."""
    gasto = coste(tok_in, tok_out)
    e = LLAMADAS_PROCESO.setdefault(int(cid), [0, 0.0]); e[0] += 1; e[1] += gasto
    c = _con()
    try:
        mes = _mes()
        if not c.execute("SELECT 1 FROM ia_uso WHERE cliente_id=? AND mes=?", (int(cid), mes)).fetchone():
            c.execute("INSERT INTO ia_uso (cliente_id, mes) VALUES (?,?)", (int(cid), mes))
        c.execute("UPDATE ia_uso SET llamadas=llamadas+1, tok_in=tok_in+?, tok_out=tok_out+?, coste=coste+? WHERE cliente_id=? AND mes=?",
                  (int(tok_in), int(tok_out), gasto, int(cid), mes))
        c.execute("INSERT INTO ia_llamadas (cliente_id, ts) VALUES (?,?)", (int(cid), time.time()))
        c.commit()
        if gasto > 0:   # avisos al administrador por gasto anormal (core.alertas); nunca rompe la llamada
            try:
                from core import alertas
                mes_coste = float(c.execute("SELECT coste FROM ia_uso WHERE cliente_id=? AND mes=?", (int(cid), mes)).fetchone()[0])
                alertas.tras_llamada(c, cid, gasto, mes_coste, PRESUPUESTO_EUR[_plan(c, cid)]); c.commit()
            except Exception: c.rollback()  # noqa: BLE001
        from core import uso
        uso.sumar(c, cid, mes, ia_llamadas=1, ia_coste=gasto)   # y por NIF: no se reinicia al borrar la cuenta
    finally:
        c.close()
