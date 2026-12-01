"""Avisos para el usuario tras un escaneo con facturas nuevas: en la app (tabla avisos, hasta que los cierra) y, si el
escaneo fue automático, también por correo (se puede desactivar: clientes.aviso_email). El escaneo manual no manda correo:
el usuario ya está mirando. Nunca rompe el escaneo: cualquier fallo se registra y ya."""
import json
import logging
import os
import time
import uuid

log = logging.getLogger("avisos")
APP_URL = os.getenv("API_APP_URL") or "https://app.cuadrano.com"
CONF_MIN = 0.85   # = core.datos.CONF_MIN


def crear(c, cid: int, tipo: str, titulo: str, texto: str = "", enlace: str = "", cuentas: dict | None = None) -> str:
    """Nuevo aviso sin leer. No hace commit."""
    aid = uuid.uuid4().hex[:16]
    c.execute("INSERT INTO avisos (id, cliente_id, ts, tipo, titulo, texto, enlace, leido, cuentas) VALUES (?,?,?,?,?,?,?,0,?)",
              (aid, int(cid), time.time(), tipo, titulo[:200], (texto or "")[:500], enlace or "", json.dumps(cuentas) if cuentas else None))
    return aid


def _cuentas(v) -> dict | None:
    try: return json.loads(v) if v else None
    except ValueError: return None


def sin_leer(c, cid: int, limite: int = 5) -> list[dict]:
    rows = c.execute("SELECT id, ts, tipo, titulo, texto, enlace, cuentas FROM avisos WHERE cliente_id=? AND leido=0 ORDER BY ts DESC LIMIT ?",
                     (int(cid), int(limite))).fetchall()
    return [{"id": r[0], "createdAt": r[1], "kind": r[2], "title": r[3], "text": r[4] or "", "link": r[5] or "", "counts": _cuentas(r[6])} for r in rows]


def leido(c, cid: int, aid: str | None = None) -> int:
    """Marca uno (o todos, sin aid) como leído. No hace commit."""
    if aid: return c.execute("UPDATE avisos SET leido=1 WHERE cliente_id=? AND id=?", (int(cid), str(aid))).rowcount
    return c.execute("UPDATE avisos SET leido=1 WHERE cliente_id=? AND leido=0", (int(cid),)).rowcount


def correo_activo(c, cid: int) -> bool:
    r = c.execute("SELECT aviso_email FROM clientes WHERE id=?", (int(cid),)).fetchone()
    return not r or r[0] is None or bool(r[0])


def _resumen(c, cid: int, desde: float) -> dict:
    """Facturas guardadas desde «desde» (alta, ISO UTC): ingresos, gastos y por revisar."""
    from datetime import datetime, timezone
    iso = datetime.fromtimestamp(desde, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {"ingreso": 0, "gasto": 0, "revisar": 0}
    for tipo, conf, cuadra in c.execute("SELECT tipo, confianza, cuadra FROM facturas WHERE cliente_id=? AND alta>=? "
                                        "AND tipo IN ('ingreso','gasto','revisar')", (int(cid), iso)).fetchall():
        if tipo == "revisar" or not cuadra or float(conf or 0) < CONF_MIN: out["revisar"] += 1
        else: out[tipo] += 1
    return out


def _frase(r: dict) -> str:
    partes = [f"{n} {'ingreso' if n == 1 else 'ingresos'}" if k == "ingreso" else f"{n} {'gasto' if n == 1 else 'gastos'}" if k == "gasto"
              else f"{n} por revisar" for k, n in (("ingreso", r["ingreso"]), ("gasto", r["gasto"]), ("revisar", r["revisar"])) if n]
    return ", ".join(partes[:-1]) + (" y " if len(partes) > 1 else "") + partes[-1] if partes else ""


def tras_escaneo(c, cid: int, nuevas: int, desde: float, manual: bool) -> None:
    """Tras un escaneo de Gmail/Drive: aviso en la app si hubo facturas nuevas y, si fue automático, correo. Hace commit."""
    if not nuevas: return
    try:
        r = _resumen(c, cid, desde)
        total = sum(r.values()) or int(nuevas)
        nuevas_txt = f"{total} {'factura nueva' if total == 1 else 'facturas nuevas'}"
        titulo = f"Escaneo terminado: {nuevas_txt}" if manual else f"Tu escaneo automático trajo {nuevas_txt}"
        texto = _frase(r)
        enlace = "/facturas/revision" if r["revisar"] else "/facturas"
        crear(c, cid, "escaneo", titulo, texto, enlace, r); c.commit()
        if manual or not correo_activo(c, cid): return
        u = c.execute("SELECT email FROM usuarios WHERE cliente_id=? LIMIT 1", (int(cid),)).fetchone()
        if not u or not u[0]: return
        cuerpo = (f"Hola:\n\n{titulo}: {texto}.\n\n"
                  + (f"Tienes {r['revisar']} por revisar: {APP_URL}{enlace}\n\n" if r["revisar"] else f"Puedes verlas aquí: {APP_URL}/facturas\n\n")
                  + f"Puedes desactivar estos correos en Ajustes › Preferencias: {APP_URL}/ajustes#preferencias\n\nCuadrano")
        from core import mailer
        if not mailer.enviar(u[0], titulo, cuerpo): log.warning("aviso por correo no enviado (cliente %s)", cid)
    except Exception as e:  # noqa: BLE001  (el aviso nunca rompe el escaneo)
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        log.warning("aviso tras escaneo: %s", type(e).__name__)


ORIGENES = {"telegram": "Telegram", "email": "tu correo reenviado"}
JUNTAR_S = 600   # varias facturas seguidas (un álbum de Telegram, un correo con 5 adjuntos) suman en un solo aviso


def tras_entrada(c, cid: int, factura_id, origen: str) -> None:
    """Factura nueva llegada por Telegram o por el correo reenviado: aviso en la app (sin correo: el usuario la acaba de
    mandar o la reenvía su buzón). Si hay uno igual sin leer de hace menos de JUNTAR_S, se suma a ese. Hace commit."""
    if not factura_id: return
    try:
        f = c.execute("SELECT tipo, confianza, cuadra FROM facturas WHERE rowid=? AND cliente_id=?", (int(factura_id), int(cid))).fetchone()
        if not f: return
        k = "revisar" if f[0] == "revisar" or not f[2] or float(f[1] or 0) < CONF_MIN else f[0] if f[0] in ("ingreso", "gasto") else "revisar"
        previo = c.execute("SELECT id, cuentas FROM avisos WHERE cliente_id=? AND tipo=? AND leido=0 AND ts>=? ORDER BY ts DESC LIMIT 1",
                           (int(cid), origen, time.time() - JUNTAR_S)).fetchone()
        r = (_cuentas(previo[1]) if previo else None) or {"ingreso": 0, "gasto": 0, "revisar": 0}
        r[k] = int(r.get(k) or 0) + 1
        total = sum(r.values())
        titulo = f"{total} {'factura nueva' if total == 1 else 'facturas nuevas'} desde {ORIGENES.get(origen, origen)}"
        enlace = "/facturas/revision" if r.get("revisar") else "/facturas"
        if previo:
            c.execute("UPDATE avisos SET ts=?, titulo=?, texto=?, enlace=?, cuentas=? WHERE id=?",
                      (time.time(), titulo, _frase(r), enlace, json.dumps(r), previo[0]))
        else: crear(c, cid, origen, titulo, _frase(r), enlace, r)
        c.commit()
    except Exception as e:  # noqa: BLE001  (el aviso nunca rompe la entrada)
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        log.warning("aviso tras entrada: %s", type(e).__name__)


def _usuario(c, uid: int):
    r = c.execute("SELECT cliente_id, email FROM usuarios WHERE id=?", (int(uid),)).fetchone()
    return (r[0], r[1]) if r else (None, None)


def _reclamar(c, cid: int, tipo: str, clave: str) -> bool:
    """True la primera vez para esta cuenta, tipo y clave. No hace commit."""
    clave = str(clave)[:200]
    if c.execute("SELECT 1 FROM avisos_envio WHERE cliente_id=? AND tipo=? AND clave=?", (int(cid), tipo, clave)).fetchone():
        return False
    try:
        c.execute("INSERT INTO avisos_envio (cliente_id, tipo, clave, ts) VALUES (?,?,?,?)", (int(cid), tipo, clave, time.time()))
        return True
    except Exception:  # noqa: BLE001  (dos webhooks a la vez)
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        return False


def _soltar(c, cid: int, tipo: str, clave: str | None = None) -> None:
    if clave: c.execute("DELETE FROM avisos_envio WHERE cliente_id=? AND tipo=? AND clave=?", (int(cid), tipo, str(clave)[:200]))
    else: c.execute("DELETE FROM avisos_envio WHERE cliente_id=? AND tipo=?", (int(cid), tipo))


def _ddmm(iso: str | None) -> str:
    if not iso: return ""
    try:
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(ZoneInfo("Europe/Madrid")).strftime("%d/%m")
    except Exception:  # noqa: BLE001
        return ""


def _euros(centimos: int) -> str:
    e = int(centimos) / 100
    return f"{int(round(e))} €" if abs(e - round(e)) < 1e-6 else f"{e:.2f}".replace(".", ",") + " €"


def importe_centimos(price_id: str | None, guardado: int | None = None) -> int | None:
    """Céntimos con IVA: el unit_amount que guardó el webhook, o el precio de ese price_id (core.sitio, los mismos que Stripe)."""
    if guardado: return int(guardado)
    if not price_id: return None
    import config
    from core.sitio import EARLY, STD
    p = config.stripe_prices()
    tabla = {p["early_month"]: EARLY[0] * 100, p["early_year"]: EARLY[1] * 100, p["pro_month"]: STD[0] * 100, p["pro_year"]: STD[1] * 100}
    v = tabla.get(price_id)
    return int(v) if v else None


def _enviar(email: str, asunto: str, cuerpo: str) -> bool:
    from core import mailer
    ok = bool(mailer.enviar(email, asunto, cuerpo))
    if not ok: log.warning("aviso por correo no enviado")
    return ok


def _bienvenida(email: str) -> bool:
    from core.sitio import plan_features
    lineas = "\n".join(f"· {f}" for f in plan_features("es", "Pro"))
    cuerpo = (f"Hola:\n\nYa tienes Cuadrano Pro. Esto es lo que incluye:\n{lineas}\n\n"
              f"Conecta tus fuentes en Ajustes › Fuentes: {APP_URL}/ajustes#fuentes\n"
              f"· Gmail y Drive: conecta Google.\n"
              f"· Telegram: «Conectar Telegram».\n"
              f"· Correo por IMAP: «Correo IMAP», con una contraseña de aplicación.\n\nCuadrano")
    return _enviar(email, "Ya tienes Cuadrano Pro", cuerpo)


def _bienvenida_prueba(email: str, fin: str | None, centimos: int | None) -> bool:
    """Alta en trialing: la prueba y el día del cobro. No dice que ya se haya cobrado ni que «se renueva»."""
    from core.sitio import plan_features
    lineas = "\n".join(f"· {f}" for f in plan_features("es", "Pro"))
    cuando, euros = _ddmm(fin), _euros(centimos) if centimos else ""
    if cuando and euros: cobro = f"El {cuando} se cobrarán {euros}."
    elif cuando: cobro = f"El {cuando} se cobra el plan."
    elif euros: cobro = f"El día 15 se cobrarán {euros}."
    else: cobro = "El día 15 se cobra el plan."
    cuerpo = (f"Hola:\n\nHas empezado la prueba de Cuadrano Pro: 14 días, con tarjeta. "
              f"No se cobra nada hasta que termine. {cobro} Si no quieres seguir, cancélala en Ajustes › Plan "
              f"({APP_URL}/ajustes#plan) antes de ese día.\n\n"
              f"Esto es lo que incluye:\n{lineas}\n\n"
              f"Conecta tus fuentes en Ajustes › Fuentes: {APP_URL}/ajustes#fuentes\n"
              f"· Gmail y Drive: conecta Google.\n"
              f"· Telegram: «Conectar Telegram».\n"
              f"· Correo por IMAP: «Correo IMAP», con una contraseña de aplicación.\n\nCuadrano")
    return _enviar(email, "Tu prueba de Cuadrano Pro", cuerpo)


def _aviso_cancelada(c, cid: int, sub_id: str, fin: str | None) -> None:
    if not _reclamar(c, cid, "cancelada", f"{sub_id}|{fin or ''}"): return
    cuando = _ddmm(fin)
    titulo = (f"Has cancelado Pro: sigue activo hasta el {cuando}. ¿Reactivar?" if cuando
              else "Has cancelado Pro: sigue activo hasta el final del periodo pagado. ¿Reactivar?")
    crear(c, cid, "cancelada", titulo, "", "/ajustes#plan"); c.commit()


def _leer_canceladas(c, cid: int) -> None:
    c.execute("UPDATE avisos SET leido=1 WHERE cliente_id=? AND tipo='cancelada' AND leido=0", (int(cid),))
    _soltar(c, cid, "cancelada"); c.commit()


def tras_webhook(c, uid: int, sub_id: str, status: str, antes_status, antes_cancela: bool, cancela: bool, fin: str | None, tipo: str) -> None:
    """Tras guardar el webhook. Correo la primera vez que pasa a active o a trialing (la prueba, con el día del cobro);
    aviso en la app al cancelar al final del periodo. Nunca lanza. El mismo sub_id no manda el correo dos veces."""
    try:
        cid, email = _usuario(c, uid)
        if not cid: return
        if status in ("active", "trialing") and _reclamar(c, cid, "suscrita", str(sub_id)):
            c.commit()
            if email:
                if status == "trialing":
                    row = c.execute("SELECT current_period_end, importe_cent, price_id FROM subscriptions WHERE stripe_subscription_id=?",
                                    (str(sub_id),)).fetchone()
                    fin_m = (row[0] if row and row[0] else None) or fin
                    cent = importe_centimos(row[2], row[1]) if row else None
                    enviado = _bienvenida_prueba(email, fin_m, cent)
                else:
                    enviado = _bienvenida(email)
                if not enviado: _soltar(c, cid, "suscrita", str(sub_id)); c.commit()
        if tipo == "customer.subscription.updated" and cancela and status in ("active", "trialing", "past_due"):
            _aviso_cancelada(c, cid, sub_id, fin)
        if tipo == "customer.subscription.deleted" or (tipo == "customer.subscription.updated" and not cancela and antes_cancela):
            _leer_canceladas(c, cid)
    except Exception as e:  # noqa: BLE001
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        log.warning("aviso de suscripción: %s", type(e).__name__)


def _con(db):
    import config
    from core.db import connect
    return connect(db or config.DB_PATH)


def tras_cancelacion(usuario_id: int, sub_id: str, fin: str | None, db: str | None = None) -> None:
    """Aviso en la app al cancelar desde la propia app (el webhook, si llega después, no lo duplica)."""
    c = _con(db)
    try:
        cid, _ = _usuario(c, usuario_id)
        if cid: _aviso_cancelada(c, cid, sub_id, fin)
    except Exception as e:  # noqa: BLE001
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        log.warning("aviso de cancelación: %s", type(e).__name__)
    finally: c.close()


def tras_reactivacion(usuario_id: int, db: str | None = None) -> None:
    """Quita el aviso de cancelación (la suscripción vuelve a renovarse)."""
    c = _con(db)
    try:
        cid, _ = _usuario(c, usuario_id)
        if cid: _leer_canceladas(c, cid)
    except Exception as e:  # noqa: BLE001
        try: c.rollback()
        except Exception: pass  # noqa: BLE001
        log.warning("aviso de reactivación: %s", type(e).__name__)
    finally: c.close()


def _en_ventana(fin_iso: str, ahora) -> bool:
    from datetime import datetime, timezone
    try:
        fin = datetime.fromisoformat(str(fin_iso).replace("Z", "+00:00"))
        if fin.tzinfo is None: fin = fin.replace(tzinfo=timezone.utc)
    except ValueError: return False
    s = (fin - ahora).total_seconds()
    return 24 * 3600 <= s <= 48 * 3600


def recordatorios_renovacion(c, ahora=None) -> int:
    """Suscripciones que se renuevan entre 24 y 48 h, sin cancelar al final y sin aviso de ese periodo. En la app y,
    si el correo de avisos sigue activo, también por email. No lanza. Devuelve cuántos avisos creó."""
    from datetime import datetime, timezone
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None: ahora = ahora.replace(tzinfo=timezone.utc)
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(subscriptions)")}
        if "current_period_end" not in cols: return 0
        extra = ", s.importe_cent" if "importe_cent" in cols else ", NULL"
        rows = c.execute(f"""SELECT s.stripe_subscription_id, s.current_period_end, s.price_id{extra}, u.cliente_id, u.email, s.status
            FROM subscriptions s JOIN usuarios u ON u.id = s.usuario_id
            WHERE s.status IN ('active','trialing','past_due') AND COALESCE(s.cancel_at_period_end, 0) = 0
              AND s.current_period_end IS NOT NULL""").fetchall()
    except Exception as e:  # noqa: BLE001
        log.warning("recordatorio de renovación: %s", type(e).__name__); return 0
    n = 0
    for sub_id, fin, price_id, cent, cid, email, status in rows:
        try:
            if not cid or not _en_ventana(fin, ahora): continue
            centimos = importe_centimos(price_id, cent)
            if centimos is None: log.warning("renovación sin importe (sub %s)", sub_id); continue
            if not _reclamar(c, int(cid), "renovacion", f"{sub_id}|{fin}"): continue
            euros = _euros(centimos)
            if status == "trialing":
                titulo = f"Tu prueba termina mañana: se cobrarán {euros}. Si no quieres seguir, cancélala en Ajustes › Plan."
            else:
                titulo = f"Tu suscripción Pro se renueva mañana ({euros})"
            crear(c, int(cid), "renovacion", titulo, "", "/ajustes#plan"); c.commit(); n += 1
            if email and correo_activo(c, int(cid)):
                cuerpo = (f"Hola:\n\n{titulo}.\n\nPuedes verlo en Ajustes › Plan: {APP_URL}/ajustes#plan\n\n"
                          f"Puedes desactivar estos correos en Ajustes › Preferencias: {APP_URL}/ajustes#preferencias\n\nCuadrano")
                _enviar(email, titulo, cuerpo)
        except Exception as e:  # noqa: BLE001
            try: c.rollback()
            except Exception: pass  # noqa: BLE001
            log.warning("recordatorio de renovación: %s", type(e).__name__)
    return n
