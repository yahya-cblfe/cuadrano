"""Buzón de reenvío: cada cliente tiene facturas+<código>@<dominio>. Cloudflare Email Routing -> Worker -> POST /inbound/email.

Los adjuntos pasan por el pipeline normal (origen 'email'). El correo de confirmación de reenvío de Gmail
se guarda para mostrar su código en Fuentes."""
import email, html, logging, re, secrets, shutil, tempfile
from email import policy
from pathlib import Path

DOMINIO_DEF = "cuadrano.com"
MAX_BYTES = 25_000_000
MAX_ADJUNTOS = 20   # por correo: limita el coste (LLM) de un correo con cientos de adjuntos
log = logging.getLogger("inbound_email")
_URL_GMAIL = re.compile(r"https://(?:mail-settings|mail)\.google\.com/[^\s\"'<>]+")
_COD_RES = (re.compile(r"#\s*(\d[\d\s-]{4,14}\d)"),
            re.compile(r"(?i)(?:confirmation\s+code|c[oó]digo\s+de\s+confirmaci[oó]n|verification\s+code|code|c[oó]digo)\D{0,25}(\d[\d\s-]{4,14}\d)"),
            re.compile(r"\b(\d{6,12})\b"))


_AUTHSERV = re.compile(r"^(?:[\w.-]+\.)?cloudflare\.net$", re.I)   # mx.cloudflare.net: lo añade Cloudflare Email Routing


def _cabecera_cloudflare(msg) -> str | None:
    """La cabecera de resultados de autenticación que puso Cloudflare: la PRIMERA (la de más arriba, la última en añadirse)
    y solo si su authserv-id es de cloudflare.net. Las que vienen más abajo las pudo escribir el remitente."""
    for nombre in ("Authentication-Results", "ARC-Authentication-Results"):
        todas = msg.get_all(nombre) or []
        if not todas: continue
        v = re.sub(r"^\s*i=\d+\s*;\s*", "", str(todas[0]))   # ARC: «i=1; mx.cloudflare.net; ...»
        autoridad = v.split(";", 1)[0].strip().split()[0] if v.strip() else ""
        return v if _AUTHSERV.match(autoridad) else None
    return None


def dkim_google(msg) -> bool:
    """El correo viene firmado por google.com según Cloudflare: dkim=pass de google.com en la cabecera que añadió Cloudflare
    (la de arriba del todo). Con cabeceras de autenticación que no son de Cloudflare arriba (escritas por el remitente),
    o la de Cloudflare sin dkim=pass de google.com: False. Sin ninguna cabecera de autenticación no se puede comprobar y,
    como antes, se acepta (con aviso en el log): así la confirmación del reenvío nunca se pierde si Cloudflare no las añade."""
    if not any(msg.get_all(n) for n in ("Authentication-Results", "ARC-Authentication-Results")):
        log.warning("correo sin cabeceras de autenticación: no se puede comprobar la firma de google.com")
        return True
    cab = _cabecera_cloudflare(msg)
    if not cab: return False
    return any(re.match(r"\s*dkim=pass\b", parte, re.I) and re.search(r"(?:header\.d=|header\.i=@)(?:[\w.-]+\.)?google\.com(?![\w.-])", parte, re.I)
               for parte in cab.split(";"))


def confirmacion_de(msg) -> tuple[str | None, str | None]:
    """(código, enlace) del correo de confirmación de reenvío de Gmail; cualquiera de los dos puede faltar."""
    asunto = str(msg.get("Subject") or "")
    crudo = html.unescape(" ".join(str(p.get_content()) for p in msg.walk() if p.get_content_type() in ("text/plain", "text/html")))
    texto = re.sub(r"<[^>]+>", " ", crudo)
    url = _URL_GMAIL.search(crudo)
    cod = None
    for rx in _COD_RES:
        for t in (asunto, texto):
            m = rx.search(t)
            if m and 6 <= len(re.sub(r"\D", "", m.group(1))) <= 12:
                cod = re.sub(r"\D", "", m.group(1)); break
        if cod: break
    return cod, (url.group(0).rstrip(".,);]") if url else None)


def _dominio() -> str:
    import os
    return (os.getenv("INBOUND_EMAIL_DOMAIN") or DOMINIO_DEF).strip().lower()


def codigo_buzon(c, cid: int) -> str:
    """Código estable del buzón del cliente (lo crea la primera vez)."""
    r = c.execute("SELECT codigo FROM email_buzones WHERE cliente_id=?", (int(cid),)).fetchone()
    if r: return r[0]
    cod = secrets.token_hex(5)   # 10 hex: corto y no adivinable
    c.execute("INSERT INTO email_buzones (cliente_id, codigo) VALUES (?,?)", (int(cid), cod)); c.commit()
    return cod


def direccion_email(cliente_id: int) -> str | None:
    """Para la UI: dirección de reenvío del cliente, o None en la demo."""
    from core.pipeline import db, es_demo
    con = db()
    try:
        if es_demo(con, cliente_id): return None
        return f"facturas+{codigo_buzon(con, cliente_id)}@{_dominio()}"
    finally: con.close()


def confirmacion_gmail(cliente_id: int) -> str | None:
    """Para la UI: código de confirmación de reenvío de Gmail recibido en el buzón, si lo hay."""
    from core.pipeline import db
    con = db()
    try:
        r = con.execute("SELECT confirmacion FROM email_buzones WHERE cliente_id=?", (int(cliente_id),)).fetchone()
        return r[0] if r and r[0] else None
    finally: con.close()


def enlace_confirmacion(cliente_id: int) -> str | None:
    """Para la UI: enlace de Google para confirmar el reenvío (solo https://mail(-settings).google.com/...)."""
    from core.pipeline import db
    con = db()
    try:
        r = con.execute("SELECT confirmacion_url FROM email_buzones WHERE cliente_id=?", (int(cliente_id),)).fetchone()
        u = r[0] if r and r[0] else None
        return u if u and _URL_GMAIL.fullmatch(u) else None
    finally: con.close()


def cliente_por_destino(c, destino: str) -> int | None:
    m = re.match(r"^[^+@]+\+([0-9a-f]{6,32})@", (destino or "").strip().lower())
    if not m: return None
    r = c.execute("SELECT cliente_id FROM email_buzones WHERE codigo=?", (m.group(1),)).fetchone()
    return r[0] if r else None


def procesar_email(raw: bytes, destino: str, con=None) -> dict:
    """Procesa un correo crudo (RFC 822) dirigido a destino. Devuelve {'estado', 'resultados'|'motivo'}."""
    from core.formatos import ACEPTADOS
    from core.pipeline import db, ingest_file, es_demo, marcar_sync
    from integrations.google_sync import nombre_seguro
    propia = con is None
    con = con or db()
    try:
        cid = cliente_por_destino(con, destino)
        if cid is None: return {"estado": "descartado", "motivo": "buzón desconocido"}
        if es_demo(con, cid): return {"estado": "descartado", "motivo": "cuenta demo de solo lectura"}
        if not (con.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone() or [None])[0]:
            return {"estado": "descartado", "motivo": "cuenta sin NIF/CIF"}   # sin NIF no se lee nada (ni gasta IA)
        msg = email.message_from_bytes(raw, policy=policy.default)
        remite = (msg.get("From") or "").lower()
        if "forwarding-noreply@google.com" in remite:
            if not dkim_google(msg):
                log.warning("confirmación de Gmail sin firma de google.com: ignorada")
                return {"estado": "descartado", "motivo": "sin firma de Google"}
            cod, url = confirmacion_de(msg)
            log.info("confirmación de Gmail: código=%s enlace=%s", bool(cod), bool(url))
            if cod or url:
                con.execute("UPDATE email_buzones SET confirmacion=?, confirmacion_url=? WHERE cliente_id=?", (cod, url, cid)); con.commit()
            return {"estado": "confirmacion", "motivo": "confirmación de Gmail guardada" if cod or url else "sin código ni enlace"}
        res = []
        for i, parte in enumerate(msg.iter_attachments()):
            if i >= MAX_ADJUNTOS: break
            nombre = nombre_seguro(parte.get_filename() or "")
            if not nombre or not nombre.lower().endswith(ACEPTADOS): continue
            datos = parte.get_payload(decode=True) or b""
            if not datos: continue
            from core.prefiltro import inline_basura
            if inline_basura(parte, nombre, datos): continue   # logo o firma incrustados en el cuerpo: sin IA
            tmp = Path(tempfile.mkdtemp()) / nombre
            try:
                tmp.write_bytes(datos)
                res.append({"archivo": nombre, **ingest_file(cid, tmp, origen="email", con=con)})
                if res[-1].get("estado") == "ok":
                    from core import avisos
                    avisos.tras_entrada(con, cid, res[-1].get("factura_id"), "email")
            finally:
                shutil.rmtree(tmp.parent, ignore_errors=True)
        if res: marcar_sync(con, cid, "email")
        return {"estado": "ok", "resultados": res}
    finally:
        if propia: con.close()