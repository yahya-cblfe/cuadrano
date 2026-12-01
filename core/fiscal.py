"""Cambiar el NIF/CIF o el nombre fiscal de una cuenta que ya tiene NIF: no se hace por descuido.

1. POST /v1/me/fiscal/code {nif?, nombre?}: comprueba el cambio (NIF válido y libre, distinto del actual) y el límite (uno
   cada CADA_DIAS días) y envía un código de 6 dígitos al correo de la cuenta (Resend). Responde a dónde se envió, cuánto
   dura y cuántas facturas cambiarían de ingreso/gasto (para avisar antes).
2. PATCH /v1/me/fiscal {nif, nombre, code}: sin código válido (el mismo cambio que se pidió, sin caducar, menos de
   INTENTOS fallos) no se guarda. Al guardar se apunta la fecha (límite) y, si cambió el NIF, se reclasifican las facturas:
   emitidas con el NIF nuevo -> ingreso, recibidas con él -> gasto, el resto -> por revisar.

Poner el primer NIF (alta, sin NIF todavía) no necesita código ni cuenta para el límite. Dirección y actividad no lo
necesitan. Sin RESEND_API_KEY: en Cloud Run se responde 503 (no se puede enviar); en local el código sale en el registro
del servidor (TODO: configurar RESEND_API_KEY en cada entorno que lo use)."""
import hashlib
import hmac
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

CADA_DIAS = 30
TTL_S = 900
INTENTOS = 5
log = logging.getLogger("fiscal")


class ErrorFiscal(Exception):
    def __init__(self, status: int, code: str, message_es: str, extra: dict | None = None):
        super().__init__(message_es)
        self.status, self.code, self.message_es, self.extra = status, code, message_es, extra or {}


def tabla(c) -> None:
    from core import esquema
    if esquema.LISTO: return   # la API ya la creó al arrancar (core.esquema): sin DDL en cada petición
    c.execute("CREATE TABLE IF NOT EXISTS fiscal_codigos (usuario_id INTEGER PRIMARY KEY, code_hash TEXT NOT NULL, caduca REAL NOT NULL, "
              "intentos INTEGER NOT NULL DEFAULT 0, nif TEXT, nombre TEXT, creado REAL)")
    from core.db import add_col
    add_col(c, "clientes", "fiscal_cambiado_at", "TEXT")   # último cambio de NIF o nombre (límite de CADA_DIAS días)


def _hash(uid: int, code: str) -> str:
    return hashlib.sha256(f"fiscal:{int(uid)}:{code}".encode()).hexdigest()


def _actual(c, cid: int) -> tuple[str, str, str | None]:
    r = c.execute("SELECT nif, nombre, fiscal_cambiado_at FROM clientes WHERE id=?", (int(cid),)).fetchone()
    return (r[0] or "", r[1] or "", r[2]) if r else ("", "", None)


def protegido(c, cid: int, cambios: dict) -> bool:
    """¿El cambio necesita código? Solo si la cuenta ya tiene NIF y cambia el NIF o el nombre."""
    tabla(c)
    nif, nombre, _ = _actual(c, cid)
    if not nif: return False
    return ("nif" in cambios and cambios["nif"] != nif) or ("nombre" in cambios and cambios["nombre"].strip() != nombre.strip())


def _limite(cambiado_at: str | None) -> datetime | None:
    """Fecha desde la que se puede volver a cambiar, o None si ya se puede."""
    if not cambiado_at: return None
    try: t = datetime.fromisoformat(str(cambiado_at).replace("Z", "+00:00"))
    except ValueError: return None
    hasta = t + timedelta(days=CADA_DIAS)
    return hasta if hasta > datetime.now(timezone.utc) else None


def _comprobar_limite(cambiado_at) -> None:
    hasta = _limite(cambiado_at)
    if hasta:
        raise ErrorFiscal(429, "fiscal_too_soon", f"Solo puedes cambiar el NIF o el nombre una vez cada {CADA_DIAS} días. "
                          f"Podrás volver a hacerlo a partir del {hasta.astimezone().strftime('%d/%m/%Y')}.", {"retryAfter": hasta.strftime("%Y-%m-%dT%H:%M:%SZ")})


def afectadas(c, cid: int, nif_nuevo: str) -> int:
    """Cuántas facturas cambiarían de tipo con el NIF nuevo (para avisar antes de pedir el código)."""
    return sum(1 for rid, t, en, rn in _filas(c, cid) if _tipo_con(nif_nuevo, en, rn) != t)


def _filas(c, cid: int):
    return c.execute("SELECT rowid, tipo, emisor_nif, receptor_nif FROM facturas WHERE cliente_id=? AND tipo IN ('ingreso','gasto','revisar')",
                     (int(cid),)).fetchall()


def _tipo_con(nif: str, emisor, receptor) -> str:
    from core.motor import limpia
    n = limpia(nif)
    return "ingreso" if limpia(emisor) == n else "gasto" if limpia(receptor) == n else "revisar"


def pedir(c, usuario: dict, cid: int, nif: str | None, nombre: str | None) -> dict:
    """Comprueba el cambio y envía el código. usuario: {id, email}."""
    from core import mailer
    tabla(c)
    nif_act, nombre_act, cambiado = _actual(c, cid)
    nuevo_nif = nif if nif and nif != nif_act else None
    nuevo_nombre = nombre.strip() if nombre and nombre.strip() != nombre_act.strip() else None
    if not (nuevo_nif or nuevo_nombre):
        raise ErrorFiscal(400, "no_changes", "No has cambiado el NIF ni el nombre.")
    if nif_act: _comprobar_limite(cambiado)
    code = f"{secrets.randbelow(10**6):06d}"
    c.execute("DELETE FROM fiscal_codigos WHERE usuario_id=?", (int(usuario["id"]),))
    c.execute("INSERT INTO fiscal_codigos (usuario_id, code_hash, caduca, intentos, nif, nombre, creado) VALUES (?,?,?,0,?,?,?)",
              (int(usuario["id"]), _hash(usuario["id"], code), time.time() + TTL_S, nuevo_nif, nuevo_nombre, time.time()))
    c.commit()
    que = " y ".join(x for x in ("el NIF/CIF" if nuevo_nif else "", "el nombre fiscal" if nuevo_nombre else "") if x)
    texto = (f"Tu código para cambiar {que} en Cuadrano es {code}.\n\nCaduca en {TTL_S // 60} minutos. Si no has sido tú, ignora este "
             "correo y cambia tu contraseña.")
    enviado = mailer.enviar(usuario["email"], f"Código para cambiar tus datos fiscales: {code}", texto)
    if not enviado:
        if os.getenv("K_SERVICE"):   # Cloud Run sin Resend: no hay forma de entregar el código
            c.execute("DELETE FROM fiscal_codigos WHERE usuario_id=?", (int(usuario["id"]),)); c.commit()
            raise ErrorFiscal(503, "mail_unavailable", "Ahora mismo no podemos enviarte el código por correo. Inténtalo en unos minutos.")
        log.warning("TODO RESEND_API_KEY sin configurar: código fiscal para el usuario %s = %s (solo en local)", usuario["id"], code)
    return {"sent": True, "to": _ocultar(usuario["email"]), "expiresIn": TTL_S,
            "affects": afectadas(c, cid, nuevo_nif) if nuevo_nif else 0, "stub": not enviado}


def comprobar(c, usuario_id: int, code: str, nif: str | None, nombre: str | None) -> None:
    """Valida el código para exactamente este cambio. Lanza ErrorFiscal si no vale."""
    tabla(c)
    r = c.execute("SELECT code_hash, caduca, intentos, nif, nombre FROM fiscal_codigos WHERE usuario_id=?", (int(usuario_id),)).fetchone()
    if not code:
        raise ErrorFiscal(403, "code_required", "Para cambiar el NIF o el nombre, pide antes el código que te enviamos por correo.")
    if not r:
        raise ErrorFiscal(400, "code_invalid", "Ese código no es válido. Pide uno nuevo.")
    h, caduca, intentos, nif_p, nombre_p = r
    if time.time() > float(caduca):
        raise ErrorFiscal(400, "code_expired", "El código ha caducado. Pide uno nuevo.")
    if int(intentos) >= INTENTOS:
        raise ErrorFiscal(429, "code_attempts", "Demasiados intentos con ese código. Pide uno nuevo.")
    if not hmac.compare_digest(h, _hash(usuario_id, str(code).strip())):
        c.execute("UPDATE fiscal_codigos SET intentos=intentos+1 WHERE usuario_id=?", (int(usuario_id),)); c.commit()
        raise ErrorFiscal(400, "code_invalid", "El código no es correcto.")
    if (nif or None) != (nif_p or None) or ((nombre or "").strip() or None) != (nombre_p or None):
        raise ErrorFiscal(400, "code_mismatch", "El código es para otro cambio. Pide uno nuevo para estos datos.")


def aplicado(c, usuario_id: int, cid: int, nif_cambiado: str | None) -> int:
    """Tras guardar: gasta el código, apunta la fecha del cambio y, con NIF nuevo, reclasifica. Devuelve cuántas cambiaron."""
    c.execute("DELETE FROM fiscal_codigos WHERE usuario_id=?", (int(usuario_id),))
    c.execute("UPDATE clientes SET fiscal_cambiado_at=? WHERE id=?", (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), int(cid)))
    n = 0
    if nif_cambiado:
        for rid, t, en, rn in _filas(c, cid):
            nuevo = _tipo_con(nif_cambiado, en, rn)
            if nuevo != t:
                c.execute("UPDATE facturas SET tipo=?, revisada=0, motivo=? WHERE rowid=? AND cliente_id=?",
                          (nuevo, "El NIF de la cuenta cambió: revisa si es ingreso o gasto" if nuevo == "revisar" else
                           "Reclasificada al cambiar el NIF de la cuenta", int(rid), int(cid)))
                n += 1
    c.commit()
    return n


def _ocultar(email: str) -> str:
    u, _, d = str(email or "").partition("@")
    return (u[:2] + "•" * max(1, len(u) - 2) + "@" + d) if d else "tu correo"
