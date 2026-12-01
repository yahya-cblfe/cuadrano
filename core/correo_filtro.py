"""Filtro de correo antes de bajar el adjunto (Gmail e IMAP). Sin IA.

Si el nombre o el asunto parecen una factura, no se salta. Un no-reply a secas no basta:
hace falta un asunto de publicidad o un nombre que no es factura. Si ese remitente ya
acabó 3 veces en No detectadas, el siguiente se salta; un nombre de factura no.
"""
import re

_SI = re.compile(r"factura|invoice|ticket|recibo|\bfra[\s_\-.]+\d", re.I)
_NO_NOMBRE = re.compile(
    r"n[oó]mina|extracto|presupuesto|albar[aá]n|nota de entrega|contrato|cat[aá]logo|newsletter|bolet[ií]n|\blogo\b|p[oó]liza",
    re.I)
_ASUNTO_NO = re.compile(r"newsletter|bolet[ií]n|unsubscribe|darse de baja|ofertas de la semana|cat[aá]logo", re.I)
_CORREO = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
MOTIVO = "No parece una factura."
MOTIVO_REMITENTE = "Este remitente suele enviar documentos que no son facturas."


def direccion(remitente) -> str:
    m = _CORREO.search(str(remitente or ""))
    return m.group(0).lower() if m else ""


def parece_factura_nombre(*trozos) -> bool:
    return any(_SI.search(str(t or "")) for t in trozos)


def motivo(remitente, asunto, nombre) -> tuple[str, str] | None:
    """(código, frase) si se puede saltar sin bajar. None si hay que bajarlo."""
    if parece_factura_nombre(nombre, asunto):
        return None
    if _NO_NOMBRE.search(str(nombre or "")) or _ASUNTO_NO.search(str(asunto or "")):
        return "no_parece_factura", MOTIVO
    return None


def antes_de_bajar(cliente_id, remitente, asunto, nombre) -> tuple[str, str] | None:
    """motivo(), o la memoria del remitente. Si la memoria no se puede leer, se baja."""
    m = motivo(remitente, asunto, nombre)
    if m:
        return m
    if parece_factura_nombre(nombre, asunto):
        return None
    try:
        from core import ia_documentos
        if ia_documentos.omitir_remitente(cliente_id, remitente):
            return "remitente_habitual", MOTIVO_REMITENTE
    except Exception:  # noqa: BLE001
        return None
    return None
