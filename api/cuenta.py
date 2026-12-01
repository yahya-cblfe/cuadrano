"""Cuenta (API v1): alta, entrar (con el código de 2FA si lo tiene), salir, contraseña olvidada, «Iniciar sesión con
Google» (solo openid email profile, core.google_login) y /me (datos, onboarding, borrar, descargar).

Diferencias con la app Streamlit: el alta es con nombre + correo + contraseña y el NIF/CIF llega después (PATCH /me); hasta
entonces no se lee ningún documento. Añadidos al contrato: POST /auth/email/verify y /auth/email/resend (solo si el envío
de correos está configurado) y los campos opcionales code (login con 2FA) y password/code (DELETE /me)."""
from urllib.parse import urlencode

from starlette.responses import JSONResponse, RedirectResponse, Response

import config
from api.base import ApiError, db_path, ip, navegador_oauth, navegador_vuelta, poner_navegador, poner_sesion, quitar_sesion, ruta, texto

PLANES_ALTA = ("pro", "founder", "free")   # ?plan= / body plan del alta: solo decide si se ofrece el pago, nunca da Pro
TERMINOS_MSG = "Debes aceptar los Términos y la Política de privacidad."


def _plan_alta(v) -> str:
    v = str(v or "").strip().lower()
    return v if v in PLANES_ALTA else "free"


PLANES = {"free": "gratis", "pro": "pro", "premium": "premium", "business": "premium"}


def _siguiente(n) -> str:
    """Solo rutas de la propia app ("/facturas"), nunca otra web ("//evil.com", "https://...")."""
    n = str(n or "/")
    return n if n.startswith("/") and not n.startswith(("//", "/\\")) else "/"


def _a_la_app(ruta_: str, **q) -> str:
    return f"{config.api_app_url()}{ruta_}" + (("&" if "?" in ruta_ else "?") + urlencode(q) if q else "")


def _msg(e: ValueError) -> str:
    m = str(e)
    return {"email y contraseña obligatorios": "Escribe tu correo y una contraseña."}.get(m, m)


# ---------- alta y sesión ----------
@ruta(sesion=False)
def registrar(request, _u, b):
    from core import auth
    if b.get("acepta_terminos") is not True: raise ApiError(400, "terms_required", TERMINOS_MSG)
    plan = _plan_alta(b.get("plan"))
    extra = {"plan": plan, "checkout": plan in ("pro", "founder")}   # checkout: la app llama a POST /billing/checkout tras entrar
    verificar = auth.verificacion_obligatoria()
    from core import nif as _nif
    nif = _nif.normalizar(texto(b.get("nif"), 30))
    if not nif: raise ApiError(400, "nif_required", "Escribe el NIF/CIF de tu negocio para terminar el alta.")
    if not _nif.valido(nif): raise ApiError(422, "nif_invalid", "NIF/CIF no válido")
    _nif_libre(nif, None)
    try:
        uid = auth.register_sin_nif(texto(b.get("email"), 254), b.get("password") or "", texto(b.get("name"), 120), db=db_path(),
                                    ip=ip(request), verificado=not verificar)
    except ValueError as e:
        if "ya registrado" in str(e):
            raise ApiError(409, "email_taken", "Ya hay una cuenta con ese correo. Entra o recupera tu contraseña.") from None
        raise ApiError(400, "invalid", _msg(e)) from None
    _guardar_cliente(_cid_de(uid), {"nif": nif})
    auth.marcar_terminos(uid, db=db_path(), cliente_en=b.get("terminos_aceptados_en"))
    auth.guardar_checkout_pendiente(uid, plan, texto(b.get("period"), 10) or "mes", db=db_path())   # sobrevive a verificar en otro dispositivo
    extra["checkout_pendiente"] = auth.checkout_pendiente(uid, db=db_path())
    if verificar:   # el correo se confirma con un código antes de entrar
        auth.enviar_codigo(uid, db=db_path())
        return {"ok": True, "verify": True, **extra}
    return poner_sesion(JSONResponse({"ok": True, **extra}), uid)


@ruta(sesion=False)
def entrar(request, _u, b):
    from core import auth
    email, ip_ = texto(b.get("email"), 254).lower(), ip(request)
    if auth.bloqueado(email, ip_, db=db_path()):
        raise ApiError(429, "too_many_attempts", "Demasiados intentos. Espera 15 minutos y vuelve a probar.")
    u = auth.login(email, b.get("password") or "", db=db_path(), ip=ip_)
    if not u: raise ApiError(401, "invalid_credentials", "Correo o contraseña incorrectos.")
    if auth.totp_activo(u["id"], db=db_path()):
        cod = texto(b.get("code"), 20)
        if not cod: raise ApiError(401, "totp_required", "Escribe el código de 6 cifras de tu app de autenticación.")
        if not auth.segundo_paso(u["id"], cod, db=db_path()):
            auth.registrar_fallo(email, ip_, db=db_path())
            raise ApiError(401, "invalid_code", "Código incorrecto.")
    if auth.verificacion_obligatoria() and not auth.email_verificado(u["id"], db=db_path()):
        auth.enviar_codigo(u["id"], db=db_path())
        raise ApiError(403, "email_unverified", "Confirma tu correo: te hemos enviado un código de 6 cifras.")
    return poner_sesion(JSONResponse({"ok": True, "checkout_pendiente": auth.checkout_pendiente(u["id"], db=db_path())}), u["id"])


@ruta(sesion=False)
def verificar_correo(request, _u, b):
    from core import auth
    u = auth.usuario_por_email(texto(b.get("email"), 254), db=db_path())
    err = auth.verificar_codigo(u["id"], texto(b.get("code"), 12), db=db_path()) if u else "El código no es correcto."
    if err: raise ApiError(400, "invalid_code", err)
    return poner_sesion(JSONResponse({"ok": True, "checkout_pendiente": auth.checkout_pendiente(u["id"], db=db_path())}), u["id"])


@ruta(sesion=False)
def reenviar_codigo(request, _u, b):
    from core import auth
    u = auth.usuario_por_email(texto(b.get("email"), 254), db=db_path())
    if u and not auth.email_verificado(u["id"], db=db_path()): auth.enviar_codigo(u["id"], db=db_path())
    return {"ok": True}   # misma respuesta exista o no la cuenta


@ruta(sesion=False)
def salir(request, _u, _b):
    from api.base import COOKIE
    from core import auth
    auth.cerrar_sesion(request.cookies.get(COOKIE), db=db_path())
    return quitar_sesion(Response(status_code=204))


@ruta(sesion=False)
def olvide(request, _u, b):
    from core import auth
    auth.solicitar_reset(texto(b.get("email"), 254), ip=ip(request), db=db_path(), enlace=f"{config.api_app_url()}/restablecer?token={{token}}")
    return {"ok": True}   # siempre igual: no revela qué correos tienen cuenta


@ruta(sesion=False)
def restablecer(request, _u, b):
    from core import auth
    try: ok = auth.restablecer(texto(b.get("token"), 200), b.get("password") or "", db=db_path())
    except ValueError as e: raise ApiError(400, "weak_password", str(e)) from None
    if not ok: raise ApiError(400, "invalid_token", "El enlace ha caducado o ya se usó. Pide uno nuevo.")
    return {"ok": True}


# ---------- «Iniciar sesión con Google» ----------
@ruta(sesion=False)
def google_inicio(request, _u, _b):
    from core import google_login
    if not google_login.disponible():
        return RedirectResponse(_a_la_app("/entrar", error="google_unavailable"), 302)
    nav = navegador_oauth(request)   # la vuelta de Google solo vale en este navegador (login CSRF)
    url = google_login.url("es", redirect_uri=f"{config.api_public_url()}/auth/google/callback",
                           siguiente=_siguiente(request.query_params.get("next")), plan=_plan_alta(request.query_params.get("plan")),
                           acepta_terminos=request.query_params.get("acepta_terminos") == "true", navegador=nav)   # solo se exige si la cuenta es nueva
    return poner_navegador(RedirectResponse(url, 302), nav)


@ruta(sesion=False)
def google_vuelta(request, _u, _b):
    from core import auth, google_login
    r = google_login.completar({k: request.query_params.get(k) for k in ("code", "state", "error")}, db=db_path(),
                               navegador=navegador_vuelta(request))
    destino = _siguiente(r.get("siguiente"))
    if r.get("nuevo"):
        n = r["nuevo"]
        if not r.get("acepta_terminos"):   # alta nueva sin la casilla: no se crea la cuenta
            return RedirectResponse(_a_la_app("/registro", error="terms_required", message=TERMINOS_MSG), 302)
        try:
            uid = auth.register_google(n["email"], n["sub"], None, db=db_path(), ip=ip(request), nombre=n.get("nombre"))
        except ValueError as e:
            return RedirectResponse(_a_la_app("/entrar", error="google_signup", message=_msg(e)), 302)
        auth.marcar_terminos(uid, db=db_path())
        plan = _plan_alta(r.get("plan"))
        auth.guardar_checkout_pendiente(uid, plan, "mes", db=db_path())
        destino_nuevo = _a_la_app("/", checkout=plan) if plan in ("pro", "founder") else _a_la_app("/")   # ?checkout=: la app abre el pago
        return poner_sesion(RedirectResponse(destino_nuevo, 302), uid)   # cuenta nueva: el onboarding pide el NIF/CIF
    u = r.get("user")
    if not u:
        codigo = "access_denied" if request.query_params.get("error") == "access_denied" else "google_login"
        return RedirectResponse(_a_la_app("/entrar", error=codigo, message=r.get("error") or ""), 302)
    if auth.totp_activo(u["id"], db=db_path()):   # el 2FA no se salta: entra con correo, contraseña y código
        return RedirectResponse(_a_la_app("/entrar", error="totp_required",
                                          message="Tu cuenta tiene verificación en dos pasos: entra con tu correo, contraseña y código."), 302)
    return poner_sesion(RedirectResponse(_a_la_app(destino), 302), u["id"])


# ---------- /me ----------
def cuenta(u: dict) -> dict:
    from core import auth, google_oauth
    from core.pipeline import db, direccion_reenvio
    c = db()
    try:
        r = c.execute("SELECT nombre, nif, regimen_iva, direccion, actividad FROM clientes WHERE id=?", (int(u["cliente_id"]),)).fetchone() or ("", "", "general", "", "")
        founder = bool(google_oauth.puede_conectar(c, u["cliente_id"]))   # Gmail/Drive: plan Pro y con plaza (o ya conectado)
        from core import uso
        uso.empezar_prueba_si_toca(c, u["cliente_id"])   # cuentas Gratis de antes con NIF: su prueba empieza ahora
        prueba = uso.prueba(c, u["cliente_id"])
    finally:
        c.close()
    try: reenvio = direccion_reenvio(u["cliente_id"]) or ""
    except Exception: reenvio = ""  # noqa: BLE001
    plan = PLANES.get(auth.get_plan(u["id"], db=db_path()) or "free", "gratis")
    return {"name": r[0] or "", "nif": r[1] or "", "email": u["email"], "vatRegime": "exento" if r[2] == "exento" else "general",
            "needsNif": not r[1], "basePlan": "gratis" if plan == "gratis" else "pro", "subscription": _suscripcion(u["id"]), "fiscal": {"nif": r[1] or "", "nombre": r[0] or "", "direccion": r[3] or "", "actividad": r[4] or ""}, "plan": "pro" if plan == "gratis" and prueba["active"] else plan, "canUseSources": plan != "gratis" or bool(prueba["active"]), "trial": prueba if plan == "gratis" else None, "forwardingAddress": reenvio,
            "founder": founder, "authProviders": auth.proveedores(u["id"], db=db_path()),
            "checkout_pendiente": auth.checkout_pendiente(u["id"], db=db_path()), "fiscalLockedUntil": _fiscal_hasta(u["cliente_id"])}


def _fiscal_hasta(cid: int) -> str | None:
    """Hasta cuándo no se puede volver a cambiar el NIF o el nombre (core.fiscal: uno cada 30 días), o None."""
    from core import fiscal
    from core.pipeline import db
    c = db()
    try:
        fiscal.tabla(c)
        r = c.execute("SELECT fiscal_cambiado_at FROM clientes WHERE id=?", (int(cid),)).fetchone()
        h = fiscal._limite(r[0] if r else None)
        return h.strftime("%Y-%m-%dT%H:%M:%SZ") if h else None
    except Exception: return None  # noqa: BLE001
    finally: c.close()


def _suscripcion(uid: int) -> dict | None:
    from core import billing
    try: return billing.estado(uid, db=db_path())
    except Exception: return None  # noqa: BLE001


@ruta()
def yo(request, u, _b):
    return cuenta(u)


@ruta(escribe=True)
def editar_yo(request, u, b):
    from core.db import IntegrityError
    from core.motor import nif_valido
    from core.nif import normalizar
    cambios = {}
    if "name" in b:
        nombre = texto(b.get("name"), 120)
        if not nombre: raise ApiError(400, "invalid_name", "El nombre no puede estar vacío.")
        cambios["nombre"] = nombre
    if "nif" in b:
        nif = normalizar(texto(b.get("nif"), 30))
        if not nif_valido(normalizar(nif)): raise ApiError(400, "invalid_nif", "Ese NIF/CIF no es válido (revisa la letra o el dígito de control).")
        cambios["nif"] = nif
    if "vatRegime" in b:
        if b.get("vatRegime") not in ("general", "exento"): raise ApiError(400, "invalid_vat_regime", "Elige régimen general o exento.")
        cambios["regimen_iva"] = b["vatRegime"]
    n = _proteger_fiscal(u, cambios, b, lambda: _guardar_cliente(u["cliente_id"], cambios))
    out = cuenta(u)
    if n is not None: out["reclassified"] = n
    return out


def _proteger_fiscal(u: dict, cambios: dict, b: dict, guardar) -> int | None:
    """NIF o nombre de una cuenta que ya tiene NIF: solo con el código del correo (core.fiscal). Guarda (guardar()) y, si
    estaba protegido, apunta el cambio y reclasifica. Devuelve cuántas facturas cambiaron de tipo, o None si no hacía falta."""
    from core import fiscal
    from core.pipeline import db
    c = db()
    try:
        if not fiscal.protegido(c, u["cliente_id"], cambios):
            c.close(); c = None
            guardar(); return None
        try: fiscal.comprobar(c, u["id"], texto(b.get("code"), 12), cambios.get("nif"), cambios.get("nombre"))
        except fiscal.ErrorFiscal as e: raise ApiError(e.status, e.code, e.message_es) from None
        antes = (c.execute("SELECT nif FROM clientes WHERE id=?", (int(u["cliente_id"]),)).fetchone() or [None])[0]
    finally:
        if c is not None: c.close()
    guardar()
    c = db()
    try:
        nif_nuevo = cambios.get("nif") if cambios.get("nif") and cambios.get("nif") != antes else None
        n = fiscal.aplicado(c, u["id"], u["cliente_id"], nif_nuevo)
    finally: c.close()
    from core.datos import invalidate
    invalidate()
    return n


@ruta(escribe=True)
def codigo_fiscal(request, u, b):
    """POST /me/fiscal/code {nif?, nombre?}: envía al correo de la cuenta el código para cambiar el NIF o el nombre.
    -> {sent, to (enmascarado), expiresIn (s), affects (facturas que cambiarían de tipo)}. Errores: nif_invalid, nif_taken,
    no_changes, fiscal_too_soon (429, retryAfter), mail_unavailable (503)."""
    from core import fiscal
    from core import nif as _nif
    from core.pipeline import db
    nif = None
    if b.get("nif"):
        nif = _nif.normalizar(texto(b.get("nif"), 30))
        if not _nif.valido(nif): raise ApiError(422, "nif_invalid", "NIF/CIF no válido")
        _nif_libre(nif, u["cliente_id"])
    nombre = texto(b.get("nombre"), 120) or None
    c = db()
    try:
        try: return fiscal.pedir(c, u, u["cliente_id"], nif, nombre)
        except fiscal.ErrorFiscal as e: raise ApiError(e.status, e.code, e.message_es) from None
    finally: c.close()


def _cid_de(uid: int) -> int:
    from core.pipeline import db
    c = db()
    try: return int(c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (int(uid),)).fetchone()[0])
    finally: c.close()


NIF_OCUPADO = "Ese NIF/CIF ya tiene su propio espacio en Cuadrano. Escríbenos si es tuyo."


def _nif_libre(nif: str, cid: int | None) -> None:
    from core.pipeline import db
    c = db()
    try:
        if c.execute("SELECT 1 FROM clientes WHERE nif=? AND id<>?", (nif, int(cid or 0))).fetchone():
            raise ApiError(409, "nif_taken", NIF_OCUPADO)
    finally:
        c.close()


def _guardar_cliente(cid: int, cambios: dict) -> None:
    """Guarda columnas de clientes; con el NIF, traspasa el uso del mes y empieza la prueba de Pro (una por NIF)."""
    from core.db import IntegrityError
    from core.pipeline import db
    u = {"cliente_id": cid}
    if "nif" in cambios: _nif_libre(cambios["nif"], cid)
    if cambios:
        c = db()
        try:
            from core import uso
            vieja = uso.clave(c, u["cliente_id"])
            nif_antes = (c.execute("SELECT nif FROM clientes WHERE id=?", (int(u["cliente_id"]),)).fetchone() or [None])[0]
            c.execute(f"UPDATE clientes SET {', '.join(k + '=?' for k in cambios)} WHERE id=?", (*cambios.values(), int(u["cliente_id"])))
            c.commit()
            uso.traspasar(c, u["cliente_id"], vieja)   # lo gastado este mes sigue contando con el NIF nuevo (o el primero)
            if "nif" in cambios and not nif_antes: uso.empezar_prueba_si_toca(c, u["cliente_id"])   # primer NIF, Gratis y sin pagar
        except IntegrityError:
            raise ApiError(409, "nif_taken", "Ese NIF/CIF ya tiene su propio espacio en Cuadrano. Escríbenos si es tuyo.") from None
        finally:
            c.close()
        from core.datos import invalidate
        invalidate()


@ruta(escribe=True)
def editar_fiscal(request, u, b):
    """PATCH /me/fiscal {nif, nombre, direccion, actividad} (todos opcionales)."""
    from core import nif as _nif
    cambios = {}
    if "nif" in b:
        nif = _nif.normalizar(texto(b.get("nif"), 30))
        if not _nif.valido(nif): raise ApiError(422, "nif_invalid", "NIF/CIF no válido")
        cambios["nif"] = nif
    for k, maximo in (("nombre", 120), ("direccion", 300), ("actividad", 200)):
        if k in b:
            v = texto(b.get(k), maximo)
            if k == "nombre" and not v: raise ApiError(400, "invalid_name", "El nombre no puede estar vacío.")
            cambios[k] = v
    n = _proteger_fiscal(u, cambios, b, lambda: _guardar_cliente(u["cliente_id"], cambios))
    out = cuenta(u)
    if n is not None: out["reclassified"] = n
    return out


@ruta(escribe=True)
def borrar_yo(request, u, b):
    from core import auth
    err = auth.eliminar_cuenta(u["id"], b.get("password") or "", texto(b.get("code"), 20) or None, db=db_path())
    if err:
        code = ("password_required" if "contraseña" in err else "subscription_active" if "suscripción" in err
                else "invalid_code" if "código" in err else "cannot_delete")
        raise ApiError(400 if code != "subscription_active" else 409, code, err)
    return quitar_sesion(Response(status_code=204))


@ruta()
def exportar_yo(request, u, _b):
    from core.datos import export_todo
    datos, _ = export_todo(u["cliente_id"], u)
    return Response(datos, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="cuadrano_mis_datos.zip"'})
