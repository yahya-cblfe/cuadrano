"""POST /v1/recordatorio-plazo: alta pública del aviso de plazos de la calculadora (doble opt-in)."""
from starlette.responses import HTMLResponse

from api.base import ApiError, db_path, ip, ruta

_MENSAJES = {
    "consent": (400, "consent_required", "Marca la casilla para recibir el aviso."),
    "email": (400, "invalid_email", "El correo electrónico no es válido."),
    "rate": (429, "too_many_attempts", "Demasiados intentos. Espera una hora y vuelve a probar."),
    "mail": (503, "mail_unavailable", "No hemos podido enviar el correo. Inténtalo de nuevo en unos minutos."),
}


def _html(titulo: str, cuerpo: str, ok: bool) -> HTMLResponse:
    pagina = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>{titulo} · Cuadrano</title></head>
<body style="font:16px/1.5 system-ui,sans-serif;max-width:36rem;margin:3rem auto;padding:0 1rem;color:#111">
<h1 style="font-size:1.6rem">{titulo}</h1><p>{cuerpo}</p>
<p><a href="https://cuadrano.com/herramientas/calculadora-modelo-303-130">Volver a la calculadora</a></p></body></html>"""
    return HTMLResponse(pagina, status_code=200 if ok else 400)


@ruta(sesion=False)
def alta(request, _u, b):
    from core.recordatorio_plazo import solicitar
    try:
        estado = solicitar(b.get("email"), ip(request), b.get("consentimiento") is True, db=db_path())
    except ValueError as e:
        status, code, msg = _MENSAJES.get(str(e), (400, "invalid", "No se ha podido apuntar el aviso."))
        raise ApiError(status, code, msg) from None
    return {"ok": True, "estado": estado}


@ruta(sesion=False)
def confirmar(request, _u, _b):
    from core.recordatorio_plazo import confirmar as confirmar_token
    ok = confirmar_token(request.query_params.get("token") or "", db=db_path())
    if ok:
        return _html("Aviso confirmado", "Te avisaremos 7 días antes de cada plazo del modelo 303 y el 130. Puedes darte de baja desde el enlace de cualquier correo.", True)
    return _html("Enlace no válido", "Este enlace no confirma el aviso. Puede que ya te hayas dado de baja o que el enlace no sea el último que te enviamos.", False)


@ruta(sesion=False)
def baja(request, _u, _b):
    from core.recordatorio_plazo import baja as baja_token
    ok = baja_token(request.query_params.get("token") or "", db=db_path())
    if ok:
        return _html("Te has dado de baja", "Ya no te avisaremos de los plazos. Si quieres que borremos el correo, escribe a soporte@cuadrano.com.", True)
    return _html("Enlace no válido", "No hemos encontrado ese aviso. Si sigues recibiéndolos, escribe a soporte@cuadrano.com.", False)
