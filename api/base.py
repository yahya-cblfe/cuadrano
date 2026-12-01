"""Piezas comunes de la API v1 (redesign/API_CONTRACT.md).

- Errores: {"error": {"code", "message_es"}} con su código HTTP; message_es se enseña tal cual al usuario. Un fallo
  inesperado es un 500 genérico (solo el tipo de excepción va al log, nunca datos ni secretos).
- Sesión: cookie HttpOnly COOKIE (Secure, SameSite=Lax, dominio API_COOKIE_DOMAIN = .cuadrano.com) con un token de
  core.auth.crear_sesion (en la BD solo su SHA-256; 30 días). La misma tabla de sesiones que la app Streamlit.
- CSRF: además de SameSite=Lax, una petición que escribe con un Origin fuera de API_ORIGINS se rechaza.
- La cuenta demo es de solo lectura: cualquier escritura devuelve 403.
- Los manejadores son funciones normales (BD, IMAP, pipeline): ruta() lee el cuerpo y los ejecuta fuera del bucle de eventos."""
import json
import logging
import os
from functools import wraps

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

import config

COOKIE = "cq_api"
GENERICO = "Algo ha fallado en Cuadrano. Inténtalo de nuevo en unos segundos."
MAX_JSON = 1_000_000
MAX_FICHEROS = 60
log = logging.getLogger("api")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message_es: str):
        super().__init__(code); self.status, self.code, self.message_es = status, code, message_es

    def respuesta(self) -> JSONResponse:
        return JSONResponse({"error": {"code": self.code, "message_es": self.message_es}}, status_code=self.status)


def db_path() -> str:
    """La BD de usuarios y facturas (como core.datos.db_path): FACTURAS_DB o facturas.db; en Cloud Run, DATABASE_URL."""
    return os.environ.get("FACTURAS_DB", "facturas.db")


def ip(request) -> str | None:
    """IP real del cliente (detrás de Cloudflare y del balanceador de Google), para limitar intentos. Con API_PROXY_SECRET,
    la que manda cuadrano-proxy (X-Cuadrano-Client-IP, su CF-Connecting-IP) y solo si la petición trae el secreto
    (api.main.SoloCloudflare); sin él, como siempre: CF-Connecting-IP solo si el último salto es de Cloudflare."""
    import ipaddress
    if config.api_proxy_secret():
        if not getattr(request.state, "via_proxy", False): return None
        try: return str(ipaddress.ip_address((request.headers.get("x-cuadrano-client-ip") or "").strip()))
        except ValueError: return request.client.host if request.client else None
    return client_ip(request.headers.get("x-forwarded-for") or "", request.headers.get("cf-connecting-ip")) or (
        request.client.host if request.client else None)


# Rangos publicados de Cloudflare (https://www.cloudflare.com/ips/). La API pasa por Cloudflare, así que la última IP de
# X-Forwarded-For es la del borde de Cloudflare (compartida por muchos usuarios), no la del cliente.
_CF_NETS = None


def _es_cloudflare(ip_: str) -> bool:
    import ipaddress
    global _CF_NETS
    if _CF_NETS is None:
        _CF_NETS = [ipaddress.ip_network(n) for n in (
            "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
            "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
            "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
            "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32")]
    try: a = ipaddress.ip_address(ip_)
    except ValueError: return False
    return any(a in n for n in _CF_NETS)


def client_ip(xff: str, cf_ip: str | None) -> str | None:
    """IP real del cliente para limitar intentos. La ÚLTIMA de X-Forwarded-For la añade Google (las anteriores las puede
    falsificar el cliente). Si esa es de Cloudflare, la IP real es CF-Connecting-IP; si no (acceso directo a *.run.app),
    CF-Connecting-IP se ignora porque cualquiera puede enviarla."""
    import ipaddress
    last = str(xff or "").split(",")[-1].strip()
    if last and cf_ip and _es_cloudflare(last):
        try: return str(ipaddress.ip_address(cf_ip.strip()))
        except ValueError: return last
    return last or None


def poner_sesion(resp: Response, usuario_id: int) -> Response:
    from core import auth
    resp.set_cookie(COOKIE, auth.crear_sesion(int(usuario_id), db=db_path()), max_age=auth.SESION_TTL, path="/", httponly=True,
                    secure=config.api_public_url().startswith("https://"), samesite="lax", domain=config.api_cookie_domain())
    return resp


def quitar_sesion(resp: Response) -> Response:
    resp.delete_cookie(COOKIE, path="/", domain=config.api_cookie_domain(), httponly=True,
                       secure=config.api_public_url().startswith("https://"), samesite="lax")
    return resp


OAUTH_COOKIE = "cq_oauth"


def navegador_oauth(request) -> str:
    """Valor aleatorio de este navegador al que se ata el state de Google (core.oauth_nav: anti login-CSRF). Se reutiliza
    la cookie si ya la trae; si no, uno nuevo que poner_navegador() deja en la respuesta que lleva a Google."""
    import secrets
    v = request.cookies.get(OAUTH_COOKIE) or ""
    return v if 20 <= len(v) <= 100 else secrets.token_urlsafe(24)


def poner_navegador(resp: Response, valor: str) -> Response:
    """Cookie HttpOnly solo de la API (sin dominio: api.cuadrano.com), SameSite=Lax: viaja en la vuelta de Google (navegación
    de primer nivel) pero no la puede poner ni leer otra web."""
    from core import oauth_nav
    resp.set_cookie(OAUTH_COOKIE, valor, max_age=oauth_nav.TTL, path="/v1", httponly=True,
                    secure=config.api_public_url().startswith("https://"), samesite="lax")
    return resp


def navegador_vuelta(request) -> str | None:
    return request.cookies.get(OAUTH_COOKIE) or None


def usuario(request) -> dict:
    from core import auth
    u = auth.usuario_por_sesion(request.cookies.get(COOKIE), db=db_path())
    if not u: raise ApiError(401, "unauthenticated", "Tu sesión ha caducado. Vuelve a entrar.")
    return u


def es_demo(cid: int) -> bool:
    from core.pipeline import db, es_demo as _demo
    c = db()
    try: return _demo(c, cid)
    finally: c.close()


def texto(v, maximo: int = 200) -> str:
    return str(v if v is not None else "").strip()[:maximo]


def _origen_ok(request) -> bool:
    o = request.headers.get("origin")
    return request.method in ("GET", "HEAD", "OPTIONS") or not o or o.rstrip("/") in config.api_origins()


def _id_ok(v) -> bool:
    """Un {id} entero fuera de 64 bits no existe nunca (y SQLite/Postgres darían un 500): 404 antes de tocar la BD."""
    try: return v is None or abs(int(str(v))) < 2**63
    except ValueError: return True   # no numérico ("google", "imap"…): lo decide cada manejador


async def _cuerpo(request, multipart: bool):
    if multipart:
        from starlette.exceptions import HTTPException
        from starlette.formparsers import MultiPartException
        try: f = await request.form(max_files=MAX_FICHEROS, max_fields=10)
        except (MultiPartException, HTTPException):   # más de 60 archivos o campos de más: un 413 claro, no un 500
            raise ApiError(413, "too_many_files", f"Puedes subir hasta {MAX_FICHEROS} archivos a la vez.") from None
        return {"files": [(x.filename or "", await x.read()) for k, x in f.multi_items() if k in ("files", "files[]") and hasattr(x, "read")],
                "fields": {k: x[:2000] for k, x in f.multi_items() if isinstance(x, str)}}
    raw = await request.body()
    if len(raw) > MAX_JSON: raise ApiError(413, "too_large", "La petición es demasiado grande.")
    if not raw.strip(): return {}
    try: body = json.loads(raw)
    except ValueError: raise ApiError(400, "invalid_json", "La petición no es válida.") from None
    if not isinstance(body, dict): raise ApiError(400, "invalid_json", "La petición no es válida.")
    return body


def ruta(*, sesion: bool = True, escribe: bool = False, multipart: bool = False):
    """Decorador de manejador fn(request, user | None, body: dict) -> Response | dict | list | None. Comprueba el origen
    (CSRF), la sesión y la demo; dict/list -> JSON 200, None -> 204."""
    def deco(fn):
        @wraps(fn)
        async def endpoint(request):
            try:
                if not _origen_ok(request): raise ApiError(403, "forbidden_origin", "Origen no permitido.")
                if not _id_ok(request.path_params.get("id")): raise ApiError(404, "not_found", "No encontramos ese elemento.")
                body = await _cuerpo(request, multipart) if request.method in ("POST", "PATCH", "PUT", "DELETE") else {}
                return await run_in_threadpool(_ejecutar, fn, request, body, sesion, escribe)
            except ApiError as e:
                return e.respuesta()
            except Exception as e:  # noqa: BLE001
                log.error("api %s %s -> %s", request.method, request.url.path, type(e).__name__)
                return ApiError(500, "internal", GENERICO).respuesta()
        return endpoint
    return deco


def _ejecutar(fn, request, body, sesion, escribe):
    u = usuario(request) if sesion else None
    if u and escribe and es_demo(u["cliente_id"]):
        raise ApiError(403, "demo", "Demo de solo lectura: no se pueden hacer cambios.")
    r = fn(request, u, body)
    if r is None: return Response(status_code=204)
    return r if isinstance(r, Response) else JSONResponse(r)
