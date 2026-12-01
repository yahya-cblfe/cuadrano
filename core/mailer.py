"""Envío de correos transaccionales (restablecer contraseña) con Resend (API HTTPS, región UE).

Env: RESEND_API_KEY y MAIL_FROM (p.ej. "Cuadrano <noreply@cuadrano.com>"). Sin clave no se envía nada (se registra)."""
import logging, os

log = logging.getLogger("mailer")


def enviar(para: str, asunto: str, texto: str) -> bool:
    key = os.getenv("RESEND_API_KEY", "")
    if not key:
        log.warning("RESEND_API_KEY no configurada: correo no enviado")
        return False
    import requests
    r = requests.post("https://api.resend.com/emails", timeout=15,
                      headers={"Authorization": f"Bearer {key}"},
                      json={"from": os.getenv("MAIL_FROM", "Cuadrano <noreply@cuadrano.com>"),
                            "to": [para], "subject": asunto, "text": texto})
    if r.status_code >= 300: log.error("Resend %s", r.status_code)   # sin cuerpo: puede llevar datos
    return r.status_code < 300