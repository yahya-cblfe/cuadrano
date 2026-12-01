"""API v1 de Cuadrano para la app nueva (redesign/API_CONTRACT.md), en Starlette (ya viene con Streamlit).

Ejecutar: python -m api.main  (escucha en $PORT, por defecto 8080; rutas bajo /v1). En Cloud Run, un servicio aparte
(api.cuadrano.com) con la misma imagen y la misma BD; sus /v1/auth/google/callback y /v1/sources/google/callback deben
estar en el cliente OAuth de Google. Config: API_PUBLIC_URL, API_APP_URL, API_ORIGINS, API_COOKIE_DOMAIN (config.py)."""
import contextlib
import hmac
import logging
import os

os.environ.setdefault("CACHE_TTL_S", "2")   # varias instancias: la caché de facturas de cada una dura 2 s (core.datos), no 30

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

import config
from api import admin, anuales, cuenta, facturas, fuentes, gestor, pagos, plazos, reminders, undetected, recordatorio

config.load_env()

RUTAS = [
    Route("/auth/register", cuenta.registrar, methods=["POST"]),
    Route("/auth/login", cuenta.entrar, methods=["POST"]),
    Route("/auth/logout", cuenta.salir, methods=["POST"]),
    Route("/auth/email/verify", cuenta.verificar_correo, methods=["POST"]),
    Route("/auth/email/resend", cuenta.reenviar_codigo, methods=["POST"]),
    Route("/auth/password/forgot", cuenta.olvide, methods=["POST"]),
    Route("/auth/password/reset", cuenta.restablecer, methods=["POST"]),
    Route("/auth/google/start", cuenta.google_inicio, methods=["GET"]),
    Route("/auth/google/callback", cuenta.google_vuelta, methods=["GET"]),
    Route("/me", cuenta.yo, methods=["GET"]),
    Route("/me", cuenta.editar_yo, methods=["PATCH"]),
    Route("/me", cuenta.borrar_yo, methods=["DELETE"]),
    Route("/me/fiscal", cuenta.editar_fiscal, methods=["PATCH"]),
    Route("/me/fiscal/code", cuenta.codigo_fiscal, methods=["POST"]),
    Route("/me/export", cuenta.exportar_yo, methods=["GET"]),
    Route("/me/gestor", gestor.mio, methods=["GET"]),
    Route("/me/gestor", gestor.crear_mio, methods=["POST"]),
    Route("/me/gestor", gestor.revocar_mio, methods=["DELETE"]),
    Route("/me/gestor/zip", gestor.zip_mio, methods=["GET"]),
    Route("/gestor/{token}", gestor.ver, methods=["GET"]),
    Route("/gestor/{token}/libro", gestor.libro, methods=["GET"]),
    Route("/gestor/{token}/zip", gestor.zip_publico, methods=["GET"]),
    Route("/summary", facturas.resumen, methods=["GET"]),
    Route("/usage", facturas.uso, methods=["GET"]),
    Route("/invoices", facturas.lista, methods=["GET"]),
    Route("/invoices/periods", facturas.periodos, methods=["GET"]),
    Route("/invoices/upload", facturas.subir, methods=["POST"]),
    Route("/invoices/delete", facturas.borrar_varias, methods=["POST"]),
    Route("/invoices/reread", facturas.releer, methods=["POST"]),
    Route("/invoices/{id}", facturas.una, methods=["GET"]),
    Route("/invoices/{id}", facturas.borrar, methods=["DELETE"]),
    Route("/invoices/{id}", facturas.editar, methods=["PATCH"]),
    Route("/invoices/{id}/file", facturas.fichero, methods=["GET"]),
    Route("/invoices/{id}/confirm", facturas.confirmar, methods=["POST"]),
    Route("/invoices/{id}/discard", facturas.descartar, methods=["POST"]),
    Route("/invoices/{id}/restore", facturas.recuperar, methods=["POST"]),
    Route("/invoices/{id}/review", facturas.a_revisar, methods=["POST"]),
    Route("/invoices/{id}/deducible", facturas.deducible_poner, methods=["POST"]),
    Route("/rules", facturas.reglas_lista, methods=["GET"]),
    Route("/notifications", facturas.avisos_lista, methods=["GET"]),
    Route("/notifications/read", facturas.avisos_leido, methods=["POST"]),
    Route("/notifications/prefs", facturas.avisos_prefs, methods=["PATCH"]),
    Route("/rules/{id}", facturas.reglas_borrar, methods=["DELETE"]),
    Route("/invoices/{id}/move-to-undetected", facturas.mover_a_no_detectadas, methods=["POST"]),
    Route("/sources", fuentes.fuentes, methods=["GET"]),
    Route("/sources/imap/test", fuentes.imap_probar, methods=["POST"]),
    Route("/sources/imap", fuentes.imap_conectar, methods=["POST"]),
    Route("/sources/telegram/link", fuentes.telegram, methods=["POST"]),
    Route("/sources/google/connect", fuentes.google_conectar, methods=["GET"]),
    Route("/sources/google/callback", fuentes.google_vuelta, methods=["GET"]),
    Route("/sources/{id}/sync", fuentes.sincronizar, methods=["POST"]),
    Route("/sources/{id}", fuentes.activar, methods=["PATCH"]),
    Route("/sources/{id}", fuentes.quitar, methods=["DELETE"]),
    Route("/jobs/{job}", fuentes.trabajo, methods=["GET"]),
    Route("/sources/google/scan", fuentes.escaneo_estado, methods=["GET"]),
    Route("/scan/cancel", fuentes.cancelar, methods=["POST"]),
    Route("/taxes", facturas.impuestos, methods=["GET"]),
    Route("/taxes/set-aside", plazos.lista, methods=["GET"]),
    Route("/taxes/set-aside", plazos.guardar, methods=["PUT"]),
    Route("/taxes/deadlines", plazos.deadlines, methods=["GET"]),
    Route("/taxes/annual/390", anuales.m390, methods=["GET"]),
    Route("/taxes/annual/347", anuales.m347, methods=["GET"]),
    Route("/admin/ia-coste", admin.ia_coste, methods=["GET"]),
    Route("/admin/deducible", admin.deducible_guardar, methods=["PUT"]),
    Route("/taxes/{model}/filed", facturas.presentado, methods=["POST"]),
    Route("/exports", facturas.exportar, methods=["GET"]),
    Route("/public/founder-offer", pagos.oferta, methods=["GET"]),
    Route("/billing/checkout", pagos.checkout, methods=["POST"]),
    Route("/billing/portal", pagos.portal, methods=["POST"]),
    Route("/billing/cancel", pagos.cancelar, methods=["POST"]),
    Route("/billing/reactivate", pagos.reactivar, methods=["POST"]),
    Route("/billing/change-plan", pagos.cambiar_plan, methods=["POST"]),
    Route("/billing/checkout-pendiente/descartar", pagos.descartar_pendiente, methods=["POST"]),
    Route("/billing/precios", pagos.precios, methods=["GET"]),
    Route("/reminders", reminders.lista, methods=["GET"]),
    Route("/reminders/{key}/dismiss", reminders.descartar, methods=["POST"]),
    Route("/undetected", undetected.lista, methods=["GET"]),
    Route("/undetected/count", undetected.contar, methods=["GET"]),
    Route("/undetected", undetected.vaciar, methods=["DELETE"]),
    Route("/undetected/{id}", undetected.estado, methods=["GET"]),
    Route("/undetected/{id}/restore", undetected.restaurar, methods=["POST"]),
    Route("/undetected/{id}", undetected.borrar, methods=["DELETE"]),
    Route("/recordatorio-plazo", recordatorio.alta, methods=["POST"]),
    Route("/recordatorio-plazo/confirmar", recordatorio.confirmar, methods=["GET"]),
    Route("/recordatorio-plazo/baja", recordatorio.baja, methods=["GET"]),
]


async def _salud(request):
    return JSONResponse({"ok": True})


@contextlib.asynccontextmanager
async def _arranque(app):
    """Esquema una vez antes de servir (core.esquema, con pg_advisory_lock en Postgres); nunca dentro de las peticiones."""
    from starlette.concurrency import run_in_threadpool
    from core import esquema
    await run_in_threadpool(esquema.preparar)
    yield


class SoloCloudflare:
    """Con API_PROXY_SECRET (config.api_proxy_secret): solo pasan las peticiones que trae cuadrano-proxy, con la cabecera
    X-Cuadrano-Proxy y ese secreto; el resto (la URL pública *.run.app, o un Worker ajeno de Cloudflare) recibe 403. Las que
    pasan quedan marcadas (request.state.via_proxy) y solo en ellas se cree la IP del cliente que manda el proxy (api.base.ip)."""
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        secreto = config.api_proxy_secret()
        if scope["type"] == "http" and secreto:
            h = dict(scope.get("headers") or [])
            if not hmac.compare_digest(h.get(b"x-cuadrano-proxy", b""), secreto.encode()):
                r = JSONResponse({"error": {"code": "forbidden", "message_es": "Acceso no permitido."}}, status_code=403)
                return await r(scope, receive, send)
            scope.setdefault("state", {})["via_proxy"] = True
        await self.app(scope, receive, send)


def crear_app() -> Starlette:
    return Starlette(lifespan=_arranque, routes=[Route("/healthz", _salud), Mount("/v1", routes=RUTAS)], middleware=[
        Middleware(SoloCloudflare),
        Middleware(CORSMiddleware, allow_origins=config.api_origins(), allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "Accept"], max_age=600)])


app = crear_app()

if __name__ == "__main__":
    import os
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")), proxy_headers=True, forwarded_allow_ips="*")
