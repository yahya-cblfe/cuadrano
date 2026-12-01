"""Último escaneo manual de cada cuenta (una fila por cliente): lo que ve la web tras recargar o si la petición cae en otra
instancia (los trabajos en vivo están en memoria, en api.fuentes). La tabla se crea al arrancar (core.esquema)."""
import time

FRESCO_S = 120        # una fila 'running' sin avanzar tanto ya no bloquea un escaneo nuevo (otra instancia)
SIN_PROGRESO_S = 600  # y pasado esto se muestra como error 'stalled'
TOPE_DURO_S = 1200    # antiguedad maxima de una fila activa (20 min), aunque siga escribiendo progreso: pasado esto, error 'timeout'
ACTIVOS = ("queued", "running")


def _json(v):
    import json
    try: return json.loads(v) if v else None
    except (TypeError, ValueError): return None


def tabla(c) -> None:
    from core import esquema
    if esquema.LISTO: return   # ya creada al arrancar
    c.execute("CREATE TABLE IF NOT EXISTS escaneos_estado (cliente_id INTEGER PRIMARY KEY, job_id TEXT, state TEXT NOT NULL, "
              "processed INTEGER NOT NULL DEFAULT 0, total INTEGER, started_at DOUBLE PRECISION, finished_at DOUBLE PRECISION, "
              "found INTEGER NOT NULL DEFAULT 0, error TEXT, actualizado DOUBLE PRECISION)")
    from core.db import add_col   # fase y ficheros encontrados (progreso durante el listado y la descarga)
    add_col(c, "escaneos_estado", "phase", "TEXT"); add_col(c, "escaneos_estado", "files_found", "INTEGER NOT NULL DEFAULT 0")
    add_col(c, "escaneos_estado", "contadores", "TEXT")   # JSON del recuento del escaneo (core.pipeline.Contadores): queda el del último


def guardar(c, cid: int, job_id: str, j: dict) -> None:
    tabla(c)
    c.execute("""INSERT INTO escaneos_estado (cliente_id, job_id, state, processed, total, started_at, finished_at, found, error, actualizado,
                 phase, files_found, contadores)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                 ON CONFLICT (cliente_id) DO UPDATE SET job_id=excluded.job_id,
                 state=CASE WHEN escaneos_estado.state='cancelled' AND escaneos_estado.job_id=excluded.job_id THEN 'cancelled'
                            ELSE excluded.state END, processed=excluded.processed,
                 total=excluded.total, started_at=excluded.started_at, finished_at=excluded.finished_at, found=excluded.found,
                 error=excluded.error, actualizado=excluded.actualizado,
                 phase=excluded.phase, files_found=excluded.files_found, contadores=COALESCE(excluded.contadores, escaneos_estado.contadores)""",
              (int(cid), job_id, j["state"], int(j["processed"]), j["total"], j["started"], j.get("finished"), int(j["found"]),
               j.get("error"), time.time(), j.get("phase"), int(j.get("files_found") or 0),
               __import__("json").dumps(j["counters"]) if j.get("counters") else None))
    c.commit()


def cancelar_fila(c, cid: int) -> str | None:
    """Cancela en la BD el escaneo activo de la cuenta (corra en la instancia que corra): su hilo lo ve (cancelado) y para.
    Devuelve el job_id cancelado, o None si no había ninguno activo."""
    tabla(c)
    r = c.execute("SELECT job_id FROM escaneos_estado WHERE cliente_id=? AND state IN ('queued','running')", (int(cid),)).fetchone()
    if not r: c.commit(); return None
    ahora = time.time()
    c.execute("UPDATE escaneos_estado SET state='cancelled', finished_at=?, actualizado=?, phase=NULL WHERE cliente_id=? AND job_id=?",
              (ahora, ahora, int(cid), r[0]))
    c.commit()
    return r[0]


def cancelado(c, cid: int, job_id: str) -> bool:
    """¿Se canceló este escaneo desde otra instancia? (la guarda de guardar() no deja que el hilo lo vuelva a poner en marcha)."""
    tabla(c)
    r = c.execute("SELECT state FROM escaneos_estado WHERE cliente_id=? AND job_id=?", (int(cid), job_id)).fetchone()
    c.commit()   # sin transacción abierta: la próxima lectura ve lo que escriba otra instancia
    return bool(r) and r[0] == "cancelled"


def leer(c, cid: int) -> dict | None:
    """La fila como un trabajo (mismas claves que en memoria) + 'jobId'; None si la cuenta nunca escaneó."""
    tabla(c)
    r = c.execute("SELECT job_id, state, processed, total, started_at, finished_at, found, error, actualizado, phase, files_found, contadores "
                  "FROM escaneos_estado WHERE cliente_id=?", (int(cid),)).fetchone()
    if not r: return None
    j = {"jobId": r[0], "state": r[1], "processed": int(r[2] or 0), "total": r[3], "started": r[4], "finished": r[5],
         "found": int(r[6] or 0), "error": r[7], "actualizado": float(r[8] or 0), "phase": r[9],
         "files_found": int(r[10] or 0), "counters": _json(r[11])}
    ahora = time.time()
    if j["state"] in ACTIVOS:   # al leer se limpia el estado viejo: ni 'escaneando' para siempre ni bloquea uno nuevo
        if j["started"] and ahora - j["started"] > TOPE_DURO_S:   # tope duro, aunque el hilo siga escribiendo progreso
            j.update(state="error", error="timeout", finished=j["started"] + TOPE_DURO_S, phase=None)
        elif ahora - j["actualizado"] > SIN_PROGRESO_S:
            j.update(state="error", error="stalled", finished=j["actualizado"], phase=None)   # el hilo murió con la instancia: no queda 'escaneando' para siempre
    return j
