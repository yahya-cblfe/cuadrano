"""Fuentes (API v1): reenvío por email, buzón por IMAP (core.imap_sync: solo lectura, contraseña cifrada), Telegram,
subida manual y Gmail/Drive (beta para las primeras cuentas, aparte del login). Una fuente por tipo; su id es el tipo.

Sincronizar (POST /sources/{id}/sync) lanza core.pipeline.sincronizar para el cliente en un hilo y GET /jobs/{id}
dice cómo va. Los trabajos viven en la memoria de esta instancia (una petición a otra instancia no los ve)."""
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from starlette.responses import RedirectResponse

import config
from api.base import ApiError, navegador_oauth, navegador_vuelta, poner_navegador, ruta, texto
from api.facturas import con_nif

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
GOOGLE_DIAS = 7   # en modo de pruebas de Google, el permiso caduca a los 7 días


def _cliente(cid: int) -> dict:
    from core.pipeline import db
    c = db()
    try:
        cur = c.execute("SELECT * FROM clientes WHERE id=?", (int(cid),))
        r = cur.fetchone(); nombres = [d[0] for d in cur.description]
    finally: c.close()
    return dict(zip(nombres, r)) if r else {}


PRO_MSG = "Disponible solo en el plan Pro"
AVISO_DOBLE = "La misma cuenta de Gmail está en Google y en IMAP: se descarga dos veces. Los duplicados no se guardan."


def _buzon(correo: str) -> str:
    """Clave comparable de un correo. En Gmail, los puntos y el +alias no cambian el buzón; googlemail.com es gmail.com."""
    s = (correo or "").strip().lower()
    if "@" not in s: return ""
    local, _, dom = s.partition("@")
    if dom in ("gmail.com", "googlemail.com"):
        local = local.split("+", 1)[0].replace(".", "")
        dom = "gmail.com"
    return f"{local}@{dom}" if local and dom else ""


def _avisar_doble(out: list[dict]) -> None:
    """Aviso, sin cambiar el escaneo: la misma cuenta en Google y en IMAP baja dos veces (el hash ya descarta la copia)."""
    g = next((s for s in out if s.get("type") == "google"), None)
    i = next((s for s in out if s.get("type") == "imap"), None)
    if not g or not i: return
    bg, bi = _buzon(g.get("label") or ""), _buzon(i.get("label") or "")
    if bg and bg == bi:
        g["warning"] = i["warning"] = AVISO_DOBLE



def _exigir_pro(c, cid: int) -> None:
    """Gmail, Drive y Telegram son del plan Pro (incluida la prueba de 14 días y cualquier suscripción activa): 403
    plan_required si no. Misma resolución de plan que GET /me (prueba lazy incluida). Las conexiones existentes no se
    borran: quedan en pausa y vuelven al ser Pro."""
    from core import uso
    from core.google_oauth import es_pro
    uso.empezar_prueba_si_toca(c, cid)
    if not es_pro(c, cid): raise ApiError(403, "plan_required", PRO_MSG)


def _a_ajustes(code: str) -> RedirectResponse:
    """Rechazo de una ruta que el navegador abre de primer nivel (conectar Google y su vuelta): nunca JSON, vuelve a Ajustes."""
    return RedirectResponse(f"{config.api_app_url()}/ajustes?error={code}#fuentes", 302)


def _imap(cid: int, cli: dict) -> dict | None:
    from core import imap_sync
    e = imap_sync.estado(cid)
    if not e or (e.get("tipo") == "microsoft" and not config.ms_oauth_enabled()): return None
    detalle = {"conectado": e["host"], "pausado": f"{e['host']} · en pausa",
               "desconectado": "Vuelve a conectar tu correo: la contraseña de aplicación ya no funciona."}.get(e["estado"], e["host"])
    return {"id": "imap", "type": "imap", "label": e["correo"], "active": e["estado"] == "conectado", "lastSync": e.get("ultima") or cli.get("last_sync_imap"),
            "detail": detalle, **({"needsReconnect": True} if e["estado"] == "desconectado" else {})}


def _google(cid: int, cli: dict, pro: bool | None = None) -> dict | None:
    from core.pipeline import db
    if not config.google_sync_enabled(): return None
    c = db()
    try: r = c.execute("SELECT email, updated_at FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone()
    finally: c.close()
    if not r: return None
    from core.google_oauth import es_pro, horarios, programa_hm
    c = db()
    try: pro, (activo, hora, minuto), horas = (es_pro(c, cid) if pro is None else pro), programa_hm(c, cid), horarios(c, cid)
    finally: c.close()
    detalle = ("Gmail y Drive: solo con el plan Pro" if not pro else "Escaneo en pausa" if not config.escaneo_google()
               else "Cada día a las " + " y ".join(f"{h:02d}:{m:02d}" for h, m in horas) if activo else "Escaneo diario desactivado")
    s = {"id": "google", "type": "google", "label": r[0] or "Gmail y Drive", "active": bool(pro and activo and config.escaneo_google()),
         "lastSync": cli.get("last_sync_gmail"), "detail": detalle, "scanEnabled": bool(activo), "scanHour": hora, "scanMinute": minuto,
         "scanTimes": [f"{h:02d}:{m:02d}" for h, m in horas],
         "scanPaused": not config.escaneo_google()}
    try:
        caduca = datetime.fromisoformat(str(r[1])) + timedelta(days=GOOGLE_DIAS)
        s.update(expiresAt=caduca.isoformat(timespec="seconds"), needsReconnect=caduca - datetime.now(timezone.utc) < timedelta(hours=24))
    except (TypeError, ValueError):
        pass
    if not pro: s["locked"] = True   # plan Gratis: conectada pero en pausa hasta que vuelva a ser Pro
    return s


def lista_fuentes(cid: int) -> list[dict]:
    from core.pipeline import direccion_reenvio, telegram_detalle
    cli = _cliente(cid)
    try: dire = direccion_reenvio(cid)
    except Exception: dire = None  # noqa: BLE001
    out = [{"id": "reenvio", "type": "reenvio", "label": "Reenvío por email", "active": bool(dire), "lastSync": cli.get("last_sync_email"),
            "detail": dire or ("Disponible pronto" if cli.get("nif") else "Añade tu NIF/CIF en Ajustes para activarla")}]
    if (i := _imap(cid, cli)): out.append(i)
    try: det_tg = telegram_detalle(cid)
    except Exception: det_tg = "Sin vincular"  # noqa: BLE001
    tg = det_tg != "Sin vincular"
    from core.google_oauth import es_pro
    from core.pipeline import db
    c = db()
    try: pro = es_pro(c, cid)
    finally: c.close()
    out.append({"id": "telegram", "type": "telegram", "label": "Telegram", "active": bool(tg) and pro, "lastSync": cli.get("last_sync_telegram"),
                "detail": PRO_MSG if not pro else det_tg, "locked": True if not pro else None})
    out.append({"id": "subida", "type": "subida", "label": "Subida manual", "active": True, "detail": "PDF, fotos, Excel o XML"})
    if (g := _google(cid, cli, pro)): out.append(g)
    _avisar_doble(out)
    return [{k: v for k, v in s.items() if v is not None} for s in out]


def _tiene_google(cid: int) -> None:
    """Existe la fuente Google de la cuenta: una sola consulta (lista_fuentes calcula todas las fuentes, ~10 conexiones)."""
    from core.pipeline import db
    c = db()
    try:
        _exigir_pro(c, cid)   # Gratis: 403 plan_required (antes que el 404)
        hay = config.google_sync_enabled() and c.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone()
    finally: c.close()
    if not hay: raise ApiError(404, "not_found", "Esa fuente no está conectada.")


def _una(cid: int, sid: str) -> dict:
    s = next((x for x in lista_fuentes(cid) if x["id"] == sid), None)
    if not s: raise ApiError(404, "not_found", "Esa fuente no está conectada.")
    return s


@ruta()
def fuentes(request, u, _b):
    return lista_fuentes(u["cliente_id"])


def _imap_datos(b: dict) -> tuple:
    try: puerto = int(b.get("port") or 993)
    except (TypeError, ValueError): puerto = 0
    return texto(b.get("user"), 254), b.get("password") or "", texto(b.get("host"), 253) or None, puerto


@ruta(escribe=True)
def imap_probar(request, u, b):
    """Prueba en seco: entra, cuenta y no guarda nada."""
    from core import imap_sync
    usuario_, clave, host, puerto = _imap_datos(b)
    try: return imap_sync.probar(usuario_, clave, host, puerto)
    except imap_sync.ErrorIMAP as e: raise ApiError(400, f"imap_{e.codigo}", e.mensaje()) from None


@ruta(escribe=True)
def imap_conectar(request, u, b):
    from core import imap_sync
    cid = u["cliente_id"]
    con_nif(cid)
    usuario_, clave, host, puerto = _imap_datos(b)
    r = imap_sync.conectar(cid, usuario_, clave, host, puerto)   # escanea Recibidos y Enviados (folders: siempre esos dos)
    if not r.get("ok"): raise ApiError(400, "imap_error", r.get("error") or "No hemos podido conectar tu correo.")
    return _una(cid, "imap")


MAX_ESCANEO_S = 900     # tope duro de un escaneo manual (~15 min): acaba con error 'timeout' y la cuenta queda libre
SIN_PROGRESO_S = 600    # sin avanzar tanto tiempo, el trabajo se da por colgado
ACTIVOS = ("queued", "running")
ESCANEOS_A_LA_VEZ = int(os.getenv("ESCANEOS_A_LA_VEZ") or 4)   # escaneos manuales trabajando a la vez en cada instancia
_TURNOS = threading.BoundedSemaphore(ESCANEOS_A_LA_VEZ)   # el resto espera «en cola», en orden, sin gastar memoria ni IA


def _iso(t) -> str | None:
    return datetime.fromtimestamp(float(t), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


def _estado(j: dict) -> dict:
    """Forma pública de un trabajo (también en estado final: processed y total siempre están)."""
    fin = j["state"] not in ACTIVOS
    total = j.get("total")
    if fin and total is None: total = j["processed"]
    d = {"state": j["state"], "processed": int(j["processed"]), "total": total, "started_at": _iso(j["started"]),
         "finished_at": _iso(j.get("finished")) if fin else None, "found": int(j["found"]),
         "phase": None if fin else j.get("phase"), "files_found": int(j.get("files_found") or 0)}
    if j.get("error"): d["error"] = j["error"]
    if j.get("counters"): d["counters"] = j["counters"]   # escaneados, facturas, no_detectadas (+ motivos), duplicadas, ya_procesadas, errores, IA
    return d


def _nuevo(cid: int, previo=None) -> dict:
    ahora = time.time()
    return {"cid": cid, "state": "queued", "processed": 0, "total": None, "found": 0, "phase": None, "files_found": 0, "started": ahora, "ts": ahora, "finished": None,
            "error": None, "cancelar": False, "hilo": None, "previo": previo}


def _vigilar() -> None:
    """Un trabajo activo que pasó el tope, cuyo hilo murió o que lleva demasiado sin avanzar se da por fallido: así la
    cuenta no queda 'escaneando' para siempre y puede lanzar otro. El hilo, si despierta, se para solo (parar())."""
    ahora = time.time()
    for j in list(_JOBS.values()):
        if j["state"] not in ACTIVOS: continue
        h = j.get("hilo")
        if j["state"] == "running" and ahora - j["started"] > MAX_ESCANEO_S + 60: motivo = "timeout"   # en cola no cuenta
        elif h is not None and not h.is_alive(): motivo = "interrupted"
        elif ahora - j["ts"] > SIN_PROGRESO_S: motivo = "stalled"
        else: continue
        j.update(state="error", error=motivo, cancelar=True, finished=ahora)


_FASES_ES = {"login": "tu cuenta de Google", "drive": "tu Google Drive", "gmail": "tu Gmail"}


def _mensaje_error(r: dict) -> str:
    """Aviso en espanol (no el texto crudo del fallo) cuando el escaneo termino con parte de las fuentes sin leer."""
    fases = [f for f in (r.get("fases_error") or []) if f in _FASES_ES]
    if fases == ["login"]: return "No hemos podido conectar con tu cuenta de Google. Vuelve a conectarla en Fuentes y escanea de nuevo."
    if fases:
        que = " y ".join(_FASES_ES[f] for f in fases if f != "login")
        return f"No hemos podido leer {que}. Hemos guardado lo que ya estaba descargado; vuelve a escanear en unos minutos."
    return "El escaneo no ha podido terminar. Hemos guardado lo ya leido; vuelve a escanear en unos minutos."


def _log(*a, **k) -> None:
    try: print(*a, **k)   # a los registros del servidor; nunca rompe el escaneo
    except Exception: pass  # noqa: BLE001


def _trabajo(jid: str, cid: int) -> None:
    """Espera su turno (como mucho ESCANEOS_A_LA_VEZ escaneos por instancia; con muchos usuarios a la vez, los demás quedan
    «en cola» con latido para que el vigilante no los dé por colgados) y escanea. Cancelar mientras espera lo saca de la cola."""
    j = _JOBS.get(jid)
    if not j: return
    latido = 0.0
    vivo = lambda: _JOBS.get(jid) is j and not j.get("cancelar") and j["state"] in ACTIVOS   # quitado de la lista: se abandona
    while not _TURNOS.acquire(timeout=2):
        if not vivo(): return
        j.update(phase="queued", ts=time.time())
        if time.time() - latido > 30:   # en la BD también: otra instancia no lo da por muerto ni lanza otro de la misma cuenta
            latido = time.time()
            try:
                from core import escaneo
                from core.pipeline import db
                c = db()
                try: escaneo.guardar(c, cid, jid, j)
                finally: c.close()
            except Exception: pass  # noqa: BLE001
    try:
        if not vivo(): return
        j["started"] = time.time()   # el tope de 15 min cuenta desde que empieza, no desde que entró en la cola
        _escanear(jid, cid)
    finally:
        _TURNOS.release()


def _escanear(jid: str, cid: int) -> None:
    """Hilo del escaneo: su propia conexión (fuera del pool de las peticiones), tiempo máximo, progreso y estado siempre cerrado."""
    from core import escaneo
    from core.pipeline import db, sincronizar
    j = _JOBS.get(jid)
    if not j: return
    previo = j.pop("previo", None)
    if previo is not None and previo.is_alive(): previo.join(60)   # el escaneo anterior (cancelado) acaba su fichero antes de empezar este
    if j["state"] == "queued": j.update(state="running", phase="listing", ts=time.time())
    c = db(propia=True)
    ultimo, mirado = [0.0], [0.0]

    def parar() -> bool:   # entre ficheros: cancelado aquí o en otra instancia (BD, como mucho cada 3 s), o pasado el tope
        if not j["cancelar"] and j["state"] == "running" and time.time() - mirado[0] > 3:
            mirado[0] = time.time()
            try:
                if escaneo.cancelado(c, cid, jid): j.update(cancelar=True, state="cancelled", finished=time.time(), phase=None)
            except Exception: pass  # noqa: BLE001
        return bool(j["cancelar"]) or j["state"] != "running" or time.time() - j["started"] > MAX_ESCANEO_S

    def persistir(forzar: bool = False) -> None:
        if not forzar and time.time() - ultimo[0] < 3: return   # como mucho una escritura cada 3 s
        ultimo[0] = time.time()
        try: escaneo.guardar(c, cid, jid, j)
        except Exception: pass  # noqa: BLE001  (el estado en BD es de cortesía: el escaneo sigue)

    def progreso(hechos: int, total: int) -> None:
        j.update(processed=int(hechos), total=int(total), ts=time.time())
        if j["state"] == "running": persistir(forzar=hechos >= total)

    def evento(fase, hechos=0, total=None, archivos=None) -> None:
        """Fase ('listing'|'downloading'|'processing') y ficheros encontrados en vivo; total None hasta que se conoce."""
        cambio = fase != j.get("phase")
        j.update(phase=fase, processed=int(hechos), total=None if total is None else int(total), ts=time.time())
        if archivos is not None: j["files_found"] = max(int(j.get("files_found") or 0), int(archivos))
        if j["state"] == "running": persistir(forzar=cambio)
    progreso.evento = evento

    def guardadas(n: int) -> None:
        """Facturas nuevas guardadas hasta ahora (found en vivo): se guarda al momento, para que cancelado/parado/caducado lo conserve."""
        j["found"] = int(n)
        if j["state"] == "running": persistir(forzar=True)
    progreso.guardadas = guardadas

    def contadores(d: dict) -> None:   # recuento en vivo (core.pipeline.Contadores): se guarda con el resto del estado
        j["counters"] = d; j["ts"] = time.time()
        if j["state"] == "running": persistir()
    progreso.contadores = contadores

    try:
        persistir(forzar=True)
        inicio = time.time()
        res = sincronizar(c, solo=int(cid), log=_log, parar=parar, ceder=0.2, progreso=progreso)
        c.rollback()
        r = (res.get(cid) or res.get(int(cid)) or {}) if isinstance(res, dict) else {}
        j["found"] = int(r.get("nuevas") or 0)   # solo filas guardadas por este escaneo
        if j["found"]:   # aviso en la app (sin correo: el usuario lo está viendo)
            from core import avisos
            avisos.tras_escaneo(c, int(cid), j["found"], inicio, manual=True)
        if j["state"] == "running":
            if time.time() - j["started"] > MAX_ESCANEO_S: j.update(state="error", error="timeout")
            elif r.get("error") or r.get("fases_error"): j.update(state="error", error=_mensaje_error(r))   # parcial: lo leido se conserva
            else: j["state"] = "done"
    except Exception as e:  # noqa: BLE001
        _log("escaneo", cid, "fallo inesperado:", type(e).__name__, str(e)[:200], flush=True)
        if j["state"] == "running": j.update(state="error", error=type(e).__name__)   # codigo corto, como siempre
    finally:
        if j["state"] in ACTIVOS: j.update(state="error", error="interrupted")
        j["finished"] = j.get("finished") or time.time(); j["phase"] = None
        if j.get("total") is None: j["total"] = j["processed"]
        try: escaneo.guardar(c, cid, jid, j)
        except Exception: pass  # noqa: BLE001
        c.close()


def _fila(cid: int) -> dict | None:
    from core import escaneo
    from core.pipeline import db
    c = db()
    try: return escaneo.leer(c, cid)
    finally: c.close()


@ruta(escribe=True)
def sincronizar(request, u, _b):
    cid, sid = u["cliente_id"], request.path_params["id"]
    if sid == "google": _tiene_google(cid)
    else: _una(cid, sid)
    con_nif(cid)
    if sid == "google" and not config.escaneo_google():
        raise ApiError(409, "google_scan_off", "El escaneo de Gmail y Drive est\u00e1 en pausa.")
    jid = uuid.uuid4().hex
    with _LOCK:   # solo memoria: nada de BD ni red con el candado cogido
        _vigilar()
        for k in [k for k, v in _JOBS.items() if time.time() - v["ts"] > 3600 and v["state"] not in ACTIVOS]: _JOBS.pop(k, None)
        actual = next((k for k, v in _JOBS.items() if v["cid"] == cid and v["state"] in ACTIVOS), None)
        if actual: return {"jobId": actual}   # una a la vez por cuenta
        previo = max((v for v in _JOBS.values() if v["cid"] == cid and v.get("hilo")), key=lambda v: v["started"], default={}).get("hilo")
        _JOBS[jid] = j = _nuevo(cid, previo)   # reservado antes de gastar el escaneo
    from core import escaneo, uso
    from core.pipeline import db
    c = db()
    try:
        fila = escaneo.leer(c, cid)   # otra instancia (o antes de un reinicio) con un escaneo vivo de esta cuenta
        if fila and fila["state"] in ACTIVOS and time.time() - fila["actualizado"] < escaneo.FRESCO_S and fila["jobId"] not in _JOBS:
            _JOBS.pop(jid, None); return {"jobId": fila["jobId"]}
        ok = uso.gastar_escaneo(c, cid)
        if ok: escaneo.guardar(c, cid, jid, j)
    except Exception:
        _JOBS.pop(jid, None); raise
    finally: c.close()
    if not ok:
        _JOBS.pop(jid, None)
        raise ApiError(429, "scan_limit", "Con el plan Gratis puedes escanear una vez por semana. P\u00e1sate a Pro para escanear sin l\u00edmite.")
    j["hilo"] = threading.Thread(target=_trabajo, args=(jid, cid), daemon=True)
    j["hilo"].start()
    return {"jobId": jid}


@ruta(escribe=True)
def cancelar(request, u, _b):
    """Cancela el escaneo en curso de la cuenta: el hilo se para entre ficheros y lotes, lo ya le\u00eddo se conserva y el estado
    pasa a 'cancelled' al momento (la cuenta puede lanzar otro de inmediato). Sin escaneo en curso: {ok, state: 'idle'}."""
    cid = u["cliente_id"]
    with _LOCK:
        _vigilar()
        j = next((v for v in _JOBS.values() if v["cid"] == cid and v["state"] in ACTIVOS), None)
    if j is None:   # el escaneo puede correr en otra instancia: se cancela en la BD y su hilo lo ve
        from core import escaneo
        from core.pipeline import db
        c = db()
        try: return {"ok": True, "state": "cancelled" if escaneo.cancelar_fila(c, cid) else "idle"}
        finally: c.close()
    with _LOCK:
        jid = next(k for k, v in _JOBS.items() if v is j)
        j.update(cancelar=True, state="cancelled", finished=time.time(), phase=None)
        if j.get("total") is None: j["total"] = j["processed"]
    from core import escaneo
    from core.pipeline import db
    c = db()
    try: escaneo.guardar(c, cid, jid, j)
    except Exception: pass  # noqa: BLE001
    finally: c.close()
    return {"ok": True, "state": "cancelled"}


@ruta()
def trabajo(request, u, _b):
    _vigilar()
    jid, cid = request.path_params["job"], u["cliente_id"]
    j = _JOBS.get(jid)
    if j and j["cid"] == cid: return {"jobId": jid, **_estado(j)}
    f = _fila(cid)   # tras recargar o en otra instancia: el último estado guardado
    if f and f["jobId"] == jid: return {"jobId": jid, **_estado(f)}
    raise ApiError(404, "not_found", "Ese trabajo no existe o ya termin\u00f3 hace tiempo.")


@ruta()
def escaneo_estado(request, u, _b):
    """Último escaneo de la cuenta (en curso o terminado); state 'idle' si nunca escaneó. Sobrevive a recargas."""
    _vigilar()
    cid = u["cliente_id"]
    vivos = [v for v in _JOBS.values() if v["cid"] == cid]
    j = max(vivos, key=lambda v: v["started"], default=None)
    jid = next((k for k, v in _JOBS.items() if v is j), None)
    if j is None or j["state"] not in ACTIVOS:
        f = _fila(cid)
        if f and (j is None or (f["started"] or 0) > j["started"]): j, jid = f, f["jobId"]
    if j is None: return {"state": "idle", "processed": 0, "total": None, "started_at": None, "finished_at": None, "found": 0,
                    "phase": None, "files_found": 0}
    return {"jobId": jid, **_estado(j)}


@ruta(escribe=True)
def activar(request, u, b):
    from core.pipeline import db
    cid, sid = u["cliente_id"], request.path_params["id"]
    if sid == "google":   # escaneo diario de Gmail/Drive: activarlo/desactivarlo y elegir la hora (Europe/Madrid)
        sets = {}
        if "active" in b: sets["google_scan_activo"] = int(bool(b["active"]))
        if "scanHour" in b:
            try: h = int(b["scanHour"])
            except (TypeError, ValueError): h = -1
            if not 0 <= h <= 23: raise ApiError(400, "invalid_hour", "Elige una hora entre 0 y 23.")
            sets["google_scan_hora"] = h
        if "scanMinute" in b:
            try: m = int(b["scanMinute"])
            except (TypeError, ValueError): m = -1
            if not 0 <= m <= 59: raise ApiError(400, "invalid_minute", "Elige los minutos entre 0 y 59.")
            sets["google_scan_minuto"] = m // 15 * 15   # cada 15 min
        if "scanTimes" in b:   # varias horas al día (como mucho 4): la primera también como hora:minuto (clientes antiguos)
            from core.google_oauth import MAX_HORAS, normalizar_horas
            if not isinstance(b["scanTimes"], list) or not b["scanTimes"] or len(b["scanTimes"]) > MAX_HORAS:
                raise ApiError(400, "invalid_times", f"Elige entre 1 y {MAX_HORAS} horas.")
            try: horas = normalizar_horas(b["scanTimes"])
            except (TypeError, ValueError): raise ApiError(400, "invalid_times", "Alguna hora no es válida (usa HH:MM).") from None
            sets["google_scan_horas"] = ",".join(f"{h:02d}:{m:02d}" for h, m in horas)
            sets["google_scan_hora"], sets["google_scan_minuto"] = horas[0]
        c = db()   # una conexión: comprobar que existe, guardar y leer (antes: dos recalculos de todas las fuentes)
        try:
            _exigir_pro(c, cid)
            if not c.execute("SELECT 1 FROM google_tokens WHERE cliente_id=?", (int(cid),)).fetchone() or not config.google_sync_enabled():
                raise ApiError(404, "not_found", "Esa fuente no está conectada.")
            if sets:
                c.execute(f"UPDATE clientes SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), int(cid))); c.commit()
        finally: c.close()
        return _google(cid, _cliente(cid))
    s = _una(cid, sid)
    if sid != "imap": raise ApiError(400, "not_supported", "Esta fuente no se puede pausar.")
    if s.get("needsReconnect"): raise ApiError(409, "needs_reconnect", "Vuelve a conectar tu correo antes de activarlo.")
    c = db()
    try:
        c.execute("UPDATE imap_cuentas SET estado=? WHERE cliente_id=?", ("conectado" if b.get("active") else "pausado", int(cid))); c.commit()
    finally: c.close()
    return _una(cid, sid)


@ruta(escribe=True)
def quitar(request, u, _b):
    from core import google_oauth, imap_sync
    from core.pipeline import db
    cid, sid = u["cliente_id"], request.path_params["id"]
    _una(cid, sid)
    if sid == "imap": imap_sync.desconectar(cid)
    elif sid == "google": google_oauth.desconectar(cid)
    elif sid == "telegram":
        c = db()
        try: c.execute("DELETE FROM telegram_chats WHERE cliente_id=?", (int(cid),)); c.commit()
        finally: c.close()
    elif sid == "reenvio":   # la dirección actual deja de leerse; si vuelves a usar el reenvío, tendrás una nueva
        c = db()
        try: c.execute("DELETE FROM email_buzones WHERE cliente_id=?", (int(cid),)); c.commit()
        finally: c.close()
    else: raise ApiError(400, "not_supported", "Esta fuente no se puede quitar.")
    return None


@ruta(escribe=True)
def telegram(request, u, _b):
    from core.pipeline import crear_enlace_telegram, db
    c = db()
    try: _exigir_pro(c, u["cliente_id"])   # Gratis: 403 plan_required (el enlace no se crea)
    finally: c.close()
    url = crear_enlace_telegram(u["cliente_id"])
    if not url: raise ApiError(503, "telegram_unavailable", "Telegram no está disponible todavía.")
    from core.pipeline import url_grupo_telegram
    grupo = url_grupo_telegram(url)
    out = {"url": url, "code": url.split("start=", 1)[-1]}
    if grupo: out["groupUrl"] = grupo   # mismo código de un solo uso: el chat privado o un grupo, no los dos
    return out


# ---------- Gmail/Drive (beta de las primeras cuentas; aparte de «Iniciar sesión con Google») ----------
def _vuelta_google() -> str:
    return f"{config.api_public_url()}/sources/google/callback"


@ruta(escribe=True)
def google_conectar(request, u, _b):
    """GET que abre el navegador de primer nivel: un rechazo vuelve a /ajustes?error=<código>#fuentes, nunca JSON.
    Orden: plan_required (no es Pro) → not_founder (Google apagado/beta cerrada) → no_slot (sin plaza entre las primeras cuentas)."""
    from core import google_oauth
    from core.pipeline import db
    cid = u["cliente_id"]
    c = db()
    try:
        try: _exigir_pro(c, cid)
        except ApiError: return _a_ajustes("plan_required")
        if not config.google_sync_enabled(): return _a_ajustes("not_founder")
        if not google_oauth.puede_conectar(c, cid): return _a_ajustes("no_slot")
    finally: c.close()
    nav = navegador_oauth(request)   # además de la sesión, el mismo navegador a la vuelta (core.oauth_nav)
    return poner_navegador(RedirectResponse(google_oauth.url_autorizacion(cid, redirect_uri=_vuelta_google(), navegador=nav), 302), nav)


@ruta(escribe=True)
def google_vuelta(request, u, _b):
    from core import google_oauth
    from core.pipeline import db
    destino = f"{config.api_app_url()}/ajustes"
    error = _a_ajustes
    if request.query_params.get("error") == "access_denied": return error("access_denied")   # rechazado o no es usuario de prueba
    c = db()
    try:
        try: _exigir_pro(c, u["cliente_id"])
        except ApiError: return error("plan_required")   # Gratis: ni se canjea el código
        if not config.google_sync_enabled() or not config.escaneo_google(): return error("scan_off")
        google_oauth.callback(c, request.query_params.get("code") or "", request.query_params.get("state") or "", u["cliente_id"],
                              redirect_uri=_vuelta_google(), navegador=navegador_vuelta(request))
    except PermissionError:
        return error("no_slot")   # sin plaza (el plan ya se comprobó)
    except ValueError:
        return error("state_expired")   # state caducado, ya usado o de otra cuenta
    except Exception:  # noqa: BLE001  (Google no responde, etc.: sin detalles)
        return error("google")
    finally:
        c.close()
    return RedirectResponse(f"{destino}#fuentes", 302)
