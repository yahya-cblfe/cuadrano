"""Endpoint HTTP mínimo para Cloud Scheduler: POST /sync sincroniza todos los clientes.

Protegido con la cabecera X-Sync-Secret (comparada con hmac.compare_digest contra SYNC_SECRET).
Ejecutar: python -m integrations.sync_server  (escucha en $PORT, por defecto 8080). Solo stdlib."""
import hmac
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import config
config.load_env()
log = logging.getLogger("sync_server")
logging.basicConfig(level=logging.INFO)
ROUTES = (os.getenv("SERVER_ROUTES") or "all").strip().lower()   # sync | stripe | all (local)
if ROUTES not in ("sync", "stripe", "all"): raise SystemExit(f"SERVER_ROUTES invalido: {ROUTES!r}")
SYNC_ON, STRIPE_ON = ROUTES in ("sync", "all"), ROUTES in ("stripe", "all")
_lock = threading.Lock()   # una sincronización a la vez
SYNC_MAX_S = int(os.getenv("SYNC_MAX_S") or 25 * 60)   # Cloud Run corta la petición a los 30 min (timeoutSeconds=1800)


def autorizado(cabecera: str | None) -> bool:
    secreto = config.sync_secret()
    if not secreto or not cabecera: return False
    return hmac.compare_digest(cabecera.encode(), secreto.encode())


def avisar_tras_sync() -> None:
    """Avisos de plazo (10 y 3 días). Nunca rompe la hora: un fallo se registra y ya."""
    try:
        from core.plazos import avisar_plazos
        from core.pipeline import db as abrir
        c2 = abrir()
        try:
            avisar_plazos(c2)
        finally:
            c2.close()
    except Exception as e:  # noqa: BLE001
        log.warning("avisos de plazos: %s", type(e).__name__)


def avisar_recordatorios_publicos() -> None:
    """Aviso de la calculadora (7 días antes), solo a quien confirmó. Nunca rompe la hora."""
    try:
        from core.recordatorio_plazo import avisar
        from core.pipeline import db as abrir
        c = abrir()
        try:
            avisar(c)
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        log.warning("recordatorios de plazo públicos: %s", type(e).__name__)


class Handler(BaseHTTPRequestHandler):
    def _json(self, code: int, obj) -> None:
        b = json.dumps(obj, default=str).encode()   # nunca un 500 por un valor raro en el resultado
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path == "/healthz": return self._json(200, {"ok": True})
        self._json(404, {"error": "no encontrado"})

    def do_POST(self):
        ruta = self.path.split("?")[0]
        if ruta == "/stripe/webhook" and STRIPE_ON: return self._stripe()
        if ruta == "/inbound/email" and SYNC_ON: return self._email()
        if ruta != "/sync" or not SYNC_ON: return self._json(404, {"error": "no encontrado"})
        if not autorizado(self.headers.get("X-Sync-Secret")): return self._json(403, {"error": "acceso denegado"})
        if not _lock.acquire(blocking=False): return self._json(409, {"error": "sync en curso"})
        try:
            import time
            from core.pipeline import db, sincronizar_todos
            fin = time.time() + SYNC_MAX_S   # antes del tiempo máximo de la petición en Cloud Run: lo que falte, la hora siguiente
            c = db()
            try:
                res = sincronizar_todos(c, log=lambda *a, **k: log.info(" ".join(map(str, a))), parar=lambda: time.time() > fin)
                try:   # barato: suscripciones que se renuevan en 24–48 h; un fallo aquí no tumba la pasada
                    from core import avisos
                    avisos.recordatorios_renovacion(c)
                except Exception as e:  # noqa: BLE001
                    log.warning("recordatorio de renovación: %s", type(e).__name__)
            finally: c.close()
            avisar_tras_sync()
            self._json(200, {"ok": True, "clientes": {str(k): v for k, v in res.items()}})
        except Exception as e:  # noqa: BLE001
            log.exception("sync falló")
            self._json(500, {"error": "error interno"})   # detalle solo en el log
        finally:
            avisar_recordatorios_publicos()
            _lock.release()

    def _stripe(self):
        """POST /stripe/webhook: cuerpo crudo + cabecera Stripe-Signature (verificada en core.billing)."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 1_000_000: return self._json(400, {"error": "longitud no valida"})
            payload = self.rfile.read(n)
            from core import billing
            res = billing.manejar_webhook(payload, self.headers.get("Stripe-Signature"))
            self._json(200, res)
        except ValueError:
            self._json(400, {"error": "firma o contenido no validos"})
        except RuntimeError:
            log.error("stripe webhook sin configurar")
            self._json(503, {"error": "pagos no configurados"})
        except Exception as e:  # noqa: BLE001
            log.exception("stripe webhook fallo")
            self._json(500, {"error": "error interno"})   # detalle solo en el log

    def _email(self):
        """POST /inbound/email: correo crudo desde el Worker de Cloudflare. Cabeceras X-Inbound-Secret y X-Destino."""
        secreto = config.inbound_email_secret()
        cab = self.headers.get("X-Inbound-Secret") or ""
        if not secreto or not hmac.compare_digest(cab.encode(), secreto.encode()): return self._json(403, {"error": "acceso denegado"})
        try:
            from core.inbound_email import procesar_email, MAX_BYTES
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BYTES: return self._json(413, {"error": "longitud no valida"})
            res = procesar_email(self.rfile.read(n), self.headers.get("X-Destino") or "")
            log.info("email -> %s", res.get("estado"))
            self._json(200, res)
        except Exception as e:  # noqa: BLE001
            log.exception("inbound email fallo")
            self._json(500, {"error": "error interno"})   # detalle solo en el log

    def log_message(self, fmt, *args):   # sin cabeceras ni query en logs
        log.info("%s %s", self.command, self.path.split("?")[0])


if __name__ == "__main__":
    if SYNC_ON and not config.sync_secret(): raise SystemExit("Falta SYNC_SECRET")
    ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler).serve_forever()
