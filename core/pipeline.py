import sqlite3, hashlib, shutil, os, json, logging, gc, re, time
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
from integrations.google_sync import login, sync_drive, sync_gmail
from core import storage, formatos
from core.db import add_col, init_db, connect
from core.qr import leer_qr
from core.motor import aplicar_qr, limpiar_nombres, rectificativa, signo_irpf, leer, clasificar, num, proveedor_conocido, ticket_sin_receptor, TICKET_MOTIVO, no_es_factura, confianza, \
    archivar_no_factura, voto_ia, senales_factura, voto_no_factura, TICKET_NEGOCIO, TICKET_PERSONAL, ticket_a_gasto, nota_iva_ticket, confianza_ticket, nif_factura_valido, reglas_nif, cuadra_ok, aplicar_impresos, limpia, numero_impreso, corregir_numero_ocr

import config
DB = config.DB_PATH
FUENTES = ("gmail", "drive", "telegram", "email", "imap")

def db(propia: bool = False) -> sqlite3.Connection:
    """Conexión a facturas.db con el esquema creado/migrado."""
    return init_db(connect(os.getenv("FACTURAS_DB") or DB, pool=not propia))   # propia: conexión fuera del pool de las peticiones   # FACTURAS_DB también si se define tras importar

def marcar_sync(c: sqlite3.Connection, cid: int, fuente: str) -> None:
    """Guarda la hora (UTC) de la última sincronización de la fuente (una de FUENTES)."""
    if fuente not in FUENTES: raise ValueError(f"fuente inválida: {fuente!r}")
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    c.execute(f"UPDATE clientes SET last_sync_{fuente}=?, last_sync=? WHERE id=?", (ts, ts, cid)); c.commit()

def clientes(c: sqlite3.Connection, cid: int | None = None) -> list[tuple]:
    """Filas (id, nombre, nif, negocio, token_google) de todos los clientes o solo del cid indicado."""
    q = "SELECT id, nombre, nif, negocio, token_google FROM clientes"
    return c.execute(q + " WHERE id=?", (cid,)).fetchall() if cid else c.execute(q).fetchall()

def cliente(c: sqlite3.Connection, cid: int) -> tuple:
    """Fila del cliente activo: (id, nombre, nif, negocio)."""
    r = c.execute("SELECT id, nombre, nif, negocio FROM clientes WHERE id=?", (cid,)).fetchone()
    if not r: raise ValueError(f"cliente {cid} no existe")
    return r[0], r[1], r[2], r[3] or ""

def cliente_por_chat(c: sqlite3.Connection, chat_id: int) -> int | None:
    """cliente_id vinculado a un chat de Telegram (tabla telegram_chats) o None si no está registrado."""
    r = c.execute("SELECT cliente_id FROM telegram_chats WHERE chat_id=?", (int(chat_id),)).fetchone()
    return r[0] if r else None

DEMO_NIF = "00000000T"   # cuenta demo pública: solo lectura

def es_demo(c, cid) -> bool:
    """True si cid es la cuenta demo (no se permite escribir en ella)."""
    r = c.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone()
    return bool(r and (r[0] or "").upper() == DEMO_NIF)

def codigo_telegram(c, cid: int, minutos: int = 30) -> str:
    """Crea un código de un solo uso para vincular Telegram al cliente cid (enlace t.me/<bot>?start=<código>)."""
    import secrets
    from datetime import datetime, timedelta, timezone
    if es_demo(c, cid): raise PermissionError("cuenta demo de solo lectura")
    cod = secrets.token_urlsafe(12)
    ahora = datetime.now(timezone.utc)
    c.execute("DELETE FROM telegram_codigos WHERE cliente_id=? OR caduca<?", (cid, ahora.isoformat()))
    c.execute("INSERT INTO telegram_codigos (codigo, cliente_id, caduca) VALUES (?,?,?)",
              (cod, cid, (ahora + timedelta(minutes=minutos)).isoformat()))
    c.commit()
    return cod

def cliente_de_codigo(c, codigo: str) -> int | None:
    """Dueño de un código de vinculación de Telegram, sin canjearlo (para comprobar su plan antes de vincular)."""
    r = c.execute("SELECT cliente_id FROM telegram_codigos WHERE codigo=?", (codigo,)).fetchone()
    return r[0] if r else None

def vincular_chat(c, chat_id: int, codigo: str) -> int | None:
    """Canjea el código: vincula chat_id al cliente y lo borra. Devuelve cliente_id o None si no vale o caducó."""
    from datetime import datetime, timezone
    r = c.execute("SELECT cliente_id, caduca FROM telegram_codigos WHERE codigo=?", (codigo,)).fetchone()
    if not r: return None
    c.execute("DELETE FROM telegram_codigos WHERE codigo=?", (codigo,))
    if r[1] < datetime.now(timezone.utc).isoformat(): c.commit(); return None
    c.execute("DELETE FROM telegram_chats WHERE chat_id=?", (int(chat_id),))
    c.execute("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (int(chat_id), r[0]))
    c.commit()
    return r[0]

def huella(ruta: Path) -> str:
    """SHA-256 del fichero (detección de copias exactas)."""
    return hashlib.sha256(ruta.read_bytes()).hexdigest()

SIN_NIF = "Antes, añade el NIF/CIF de tu negocio en Ajustes: sin él no sabemos qué facturas son tuyas."
CUENTAN = ("ingreso", "gasto", "revisar")   # lo que gasta el cupo mensual: lo que no es factura o es un ticket personal, no

def procesar(ruta: Path, con: sqlite3.Connection, cid: int, nif: str | None = None, negocio: str | None = None, nombre: str | None = None,
             origen: str | None = None, contar: bool = True, forzar: bool = False, anotar: bool = True) -> str:
    """Procesa un documento del cliente cid (ver _procesar); toda la IA que use cuenta para ese cliente (core.ia_limites).
    Sin NIF/CIF del cliente no se lee nada (LimiteFacturas). contar=False (releer una factura ya guardada): ni se comprueba
    ni gasta el cupo mensual de facturas. forzar=True salta repetida, plantilla, tope de páginas, «no es tuya», antigua y duplicada."""
    from core import ia_limites
    if not (con.execute("SELECT nif FROM clientes WHERE id=?", (int(cid),)).fetchone() or [None])[0]:
        raise LimiteFacturas(SIN_NIF)
    if contar: comprobar_cupo(con, cid)   # LimiteFacturas (subclase de LimiteIA) si la cuenta llegó a su tope mensual de facturas
    from core import ia_documentos
    r = "error"
    with ia_limites.para(cid), ia_documentos.contar() as acc:
        try:
            r = _procesar(ruta, con, cid, nif, negocio, nombre, origen, forzar, anotar)
        finally:   # coste de la IA de este documento y en qué acabó (core.ia_documentos)
            ia_documentos.registrar(con, cid, ruta, origen, r, getattr(ULTIMO, "codigo", None), acc,
                                    paginas=getattr(ULTIMO, "paginas", None), h=getattr(ULTIMO, "hash", None),
                                    ia=bool(getattr(ULTIMO, "ia", False)), etapa=getattr(ULTIMO, "etapa", None))
    if contar and r in CUENTAN: _sumar_factura(con, cid)
    return r

# ---------- tope mensual de facturas por cuenta (todas las fuentes: subidas, Gmail/Drive, Telegram, correo) ----------
FACTURAS_MES = {"free": 10, "pro": 1000, "premium": 3000}   # free = mismo límite que ya tenían las subidas (core.subidas.LIMITE_MES)
AVISO_PCT = 80   # la UI avisa a partir de este porcentaje

def _limite_cls():
    from core.ia_limites import LimiteIA
    class LimiteFacturas(LimiteIA):
        """La cuenta ha llegado a su tope mensual de facturas. El mensaje es para el usuario."""
    return LimiteFacturas

LimiteFacturas = _limite_cls()

def _mes_madrid() -> str:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Y-%m")

def _tabla_uso(c) -> None:
    from core import esquema
    if esquema.LISTO: return   # ya creada al arrancar (core.esquema)
    c.execute("CREATE TABLE IF NOT EXISTS facturas_uso (cliente_id INTEGER NOT NULL, mes TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, "
              "PRIMARY KEY (cliente_id, mes))")

def _sumar_factura(c, cid) -> None:
    _tabla_uso(c); mes = _mes_madrid()
    if not c.execute("SELECT 1 FROM facturas_uso WHERE cliente_id=? AND mes=?", (int(cid), mes)).fetchone():
        c.execute("INSERT INTO facturas_uso (cliente_id, mes, n) VALUES (?,?,0)", (int(cid), mes))
    c.execute("UPDATE facturas_uso SET n=n+1 WHERE cliente_id=? AND mes=?", (int(cid), mes)); c.commit()
    from core import uso
    uso.sumar(c, cid, mes, facturas=1)   # y por NIF: borrar la cuenta y volver a darse de alta no lo reinicia

def uso_mensual(cliente_id: int, con=None) -> dict:
    """Facturas guardadas este mes natural (Europe/Madrid) por la cuenta: {'usadas', 'limite', 'pct'} (pct 0-100, float)."""
    from core.ia_limites import _plan
    propia = con is None
    c = con or db()
    try:
        _tabla_uso(c)
        r = c.execute("SELECT n FROM facturas_uso WHERE cliente_id=? AND mes=?", (int(cliente_id), _mes_madrid())).fetchone()
        lim = FACTURAS_MES.get(_plan(c, cliente_id), FACTURAS_MES["free"])
        from core import uso
        por_nif = int(uso.leer(c, cliente_id, _mes_madrid())["facturas"])
    finally:
        if propia: c.close()
    n = max(int(r[0]) if r else 0, por_nif)   # el mayor: por cuenta (de siempre) o por NIF (sobrevive a borrar la cuenta)
    return {"usadas": n, "limite": lim, "pct": min(100.0, round(100.0 * n / lim, 1)) if lim else 100.0}

def motivo_limite(lim: int) -> str:
    return f"Has llegado al límite de {lim:,} facturas este mes. Escríbenos y lo ampliamos.".replace(",", ".")

def comprobar_cupo(con, cid) -> None:
    """LimiteFacturas si la cuenta ya tiene >= 100 % de su tope mensual de facturas."""
    u = uso_mensual(cid, con)
    if u["usadas"] >= u["limite"]: raise LimiteFacturas(motivo_limite(u["limite"]))

import threading as _threading
ULTIMO = _threading.local()   # por hilo: motivo y código del último descarte de procesar() y si se llegó a usar la IA


def ultimo_descarte() -> tuple[str | None, str | None, bool]:
    """(código, motivo, ¿usó la IA?) del último documento que procesó este hilo."""
    return getattr(ULTIMO, "codigo", None), getattr(ULTIMO, "motivo", None), bool(getattr(ULTIMO, "ia", False))


CONF_MIN = 0.85   # = core.datos.CONF_MIN: por debajo, por revisar


def _segunda(ruta, text, nif, d, tipo, cuadra, conf) -> float:
    """Documento con texto por debajo de CONF_MIN: segunda lectura con imagen + texto (core.motor.segunda_lectura).
    Si coincide, rellena el nombre de la otra parte si faltaba y la confianza sube, salvo problemas de verdad (tu NIF no
    sale, un NIF que no pasa el control, importes que no cuadran). Si no coincide, sigue por revisar y dice en qué."""
    from core.motor import contrastar, nif_mal_leido, nombre_valido, segunda_lectura
    d2 = segunda_lectura(ruta, text, nif)
    if not d2: return conf
    dif = contrastar(d, d2, tipo, nif)
    if dif:
        d["motivo"] = ((d.get("motivo") or "") + "; segunda lectura difiere: " + ", ".join(dif)).lstrip("; ")
        return min(conf, 0.5)
    lado = "receptor" if tipo == "ingreso" else "emisor"
    if not nombre_valido(d.get(f"{lado}_nombre")):   # la segunda lectura trae el nombre que faltaba (o era un hueco)
        otro = d2.get(f"{lado}_nombre") if limpia(d2.get(f"{lado}_nif")) == limpia(d.get(f"{lado}_nif")) else None
        if nombre_valido(otro): d[f"{lado}_nombre"] = str(otro).strip()[:200]
    duro = d.get("sin_mi_nif") or not cuadra or any(nif_mal_leido(d.get(k)) for k in ("emisor_nif", "receptor_nif"))
    nueva = confianza(d, cuadra, tipo)
    d["motivo"] = ((d.get("motivo") or "") + "; segunda lectura coincide").lstrip("; ")
    return max(conf, nueva) if duro else max(conf, nueva, min(0.9, nueva + 0.2))


def _criba_no(ruta) -> bool:
    """True solo si la criba barata está segura de que no es una factura. Cualquier fallo: False (se lee igual)."""
    try:
        from core import criba
        return criba.descartar(ruta)
    except Exception:  # noqa: BLE001
        return False


def _hay_no_detectadas(con, cid) -> bool:
    """¿La cuenta tiene alguna regla «a No detectadas»? (si no, ni se mira el texto antes de la IA)"""
    try: return bool(con.execute("SELECT 1 FROM reglas_aprendidas WHERE cliente_id=? AND tipo='no_detectada' LIMIT 1", (int(cid),)).fetchone())
    except Exception: return False  # noqa: BLE001  (BD sin la tabla todavía)


def _apuntar_descarte(anotar: bool, cid, ruta, motivo: str, codigo: str) -> None:
    """Deja el fichero en No detectadas (motivo + bytes en sync/<cid>/.nd/): Drive, Gmail, Telegram, subidas y correo."""
    ULTIMO.codigo, ULTIMO.motivo = codigo, motivo
    if not anotar:   # releer una factura ya guardada: si no se reemplaza, sigue en su sitio; no es una no detectada
        return
    try:   # apuntar nunca debe romper el escaneo ni cambiar el resultado de procesar
        from core.no_detectadas import fuente_de_nombre, ids_de_fichero, registrar_descartado
        src = fuente_de_nombre(getattr(ruta, "name", ""))
        if not src:
            return
        drive_id, gmail_id = ids_de_fichero(cid, ruta.name)
        try:
            data = Path(ruta).read_bytes()
        except OSError:
            data = None
        rem = None
        try:
            from core import ia_documentos
            rem = ia_documentos.remitente_de(cid, ruta.name)
            if rem and codigo in ia_documentos.CODIGOS_REMITENTE:
                ia_documentos.anotar_remitente(cid, rem)
        except Exception:  # noqa: BLE001
            rem = None
        registrar_descartado(cid, src, ruta.name, motivo, codigo, drive_id=drive_id, gmail_message_id=gmail_id, data=data,
                             remitente=rem)
    except Exception as e:  # noqa: BLE001
        print("No detectadas: no se pudo apuntar", type(e).__name__, str(e)[:120])


def _procesar(ruta: Path, con: sqlite3.Connection, cid: int, nif: str | None = None, negocio: str | None = None, nombre: str | None = None,
              origen: str | None = None, forzar: bool = False, anotar: bool = True) -> str:
    """Procesa un documento del cliente cid y lo guarda en facturas.
    Devuelve el tipo ('ingreso'/'gasto'/'revisar'; 'no_factura' si seguro que no es una factura, que se guarda aparte en
    'No son facturas'; 'descartar' si es un ticket de un proveedor que el usuario dijo que no es del negocio) o el motivo
    de descarte ('repetida', 'duplicada', 'no es tuya', 'antigua', ...)."""
    ULTIMO.codigo = ULTIMO.motivo = None; ULTIMO.ia = False; ULTIMO.paginas = ULTIMO.hash = None; ULTIMO.etapa = None
    if nif is None or nombre is None or negocio is None:
        r = con.execute("SELECT nombre, nif, negocio FROM clientes WHERE id=?", (cid,)).fetchone()
        if not r: raise ValueError(f"cliente {cid} no existe")
        nombre = r[0] if nombre is None else nombre
        nif = r[1] if nif is None else nif
        negocio = (r[2] or "") if negocio is None else negocio
    h = huella(ruta); ULTIMO.hash = h
    if not forzar and con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (hash=? OR file_hash=?)", (cid, h, h)).fetchone():
        _apuntar_descarte(anotar, cid, ruta, "Ya estaba en Cuadrano (el mismo archivo).", "repetida")
        return "repetida"
    if not forzar:   # el mismo archivo ya acabó en No detectadas (p. ej. las condiciones en PDF de cada correo): sin IA otra vez
        from core import ia_documentos
        if ia_documentos.ya_descartado(con, cid, h):
            _apuntar_descarte(anotar, cid, ruta, "Ya se descartó antes (el mismo archivo).", "ya_descartada")
            return "descartada"
    if not forzar and str(ruta).lower().endswith(".pdf"):
        import pdfplumber
        with pdfplumber.open(ruta) as _p:
            ULTIMO.paginas = len(_p.pages)
            if len(_p.pages) > 10:
                _apuntar_descarte(anotar, cid, ruta, "Tiene más de 10 páginas.", "mas_de_10_paginas")
                return "descartada"
    e = formatos.ext(ruta)
    if e not in formatos.ACEPTADOS: return "formato no soportado"
    if e in formatos.ZIP_EXT:   # xlsx/docx/ods/odt son un ZIP: una zip bomb no se abre nunca (ni para ver si es plantilla)
        try: formatos.comprobar_zip(ruta)
        except formatos.ZipPeligroso:
            _apuntar_descarte(anotar, cid, ruta, "El documento está dañado o es demasiado grande por dentro.", "documento_danado")
            return "descartada"
    if not forzar:   # logos, firmas e imágenes del cuerpo del correo: sin IA
        from core import prefiltro
        basura = prefiltro.imagen_basura(ruta)
        if basura:
            _apuntar_descarte(anotar, cid, ruta, basura[1], basura[0])
            return "descartada"
    if not forzar and e in (".xlsx", ".xls") and formatos.solo_plantillas(ruta):
        _apuntar_descarte(anotar, cid, ruta, "Es una plantilla sin rellenar.", "plantilla")
        return "descartada"   # plantilla de factura sin rellenar: no se reintenta
    if not forzar and e in formatos.IMG_CONV and formatos.n_paginas(ruta) > formatos.MAX_PAGINAS:
        _apuntar_descarte(anotar, cid, ruta, "Tiene más de 10 páginas.", "mas_de_10_paginas")
        return "descartada"
    if not forzar and e not in formatos.XML_EXT:   # filtro de texto (gratis): sin el NIF del titular o sin pinta de factura, no llega a la IA
        from core import prefiltro
        pre = prefiltro.revisar(ruta, nif)
        if pre:
            _apuntar_descarte(anotar, cid, ruta, pre[1], pre[0])
            return "no es tuya" if pre[0] in ("sin_nif_titular", "nif_distinto") else "descartada"
    if not forzar and e not in formatos.XML_EXT and _hay_no_detectadas(con, cid):   # antes de la IA, gratis
        from core import prefiltro, reglas
        t0 = prefiltro.texto_de(ruta) or ""
        if t0 and reglas.no_detectada_por_texto(con, cid, prefiltro.otros_nifs(t0, nif)):
            _apuntar_descarte(anotar, cid, ruta, "La mandaste a No detectadas (según tus correcciones).", "segun_correcciones")
            return "descartada"
    if not forzar and e not in formatos.XML_EXT and _criba_no(ruta):
        ULTIMO.etapa = "criba"   # una llamada corta, no la lectura completa (core.ia_documentos)
        _apuntar_descarte(anotar, cid, ruta, "No parece una factura.", "no_parece_factura")
        return "descartada"
    ULTIMO.ia = True
    d, text = leer(ruta, nif)
    xml = "formato" in d
    if "error" in d: return d["error"]
    leidos = (d.get("emisor_nif"), d.get("receptor_nif"))   # tal cual los leyó la IA (clasificar los reescribe): para el voto
    visto = text if text else " ".join(str(d.get(k, "")) for k in ("emisor_nif", "receptor_nif"))
    ticket = False
    from core import prefiltro
    if not prefiltro.lleva_nif(visto, nif):   # regla del NIF del titular (normalizado), con lo leído por la IA en fotos y escaneos
        if not forzar and not ticket_sin_receptor(text, d):
            otros = prefiltro.otros_nifs(text, nif) if text else {x for x in (limpia(d.get("emisor_nif")), limpia(d.get("receptor_nif")))
                                                                 if x and x not in ("SINNIF", limpia(nif))}
            codigo_nif, motivo_nif = prefiltro.motivo_sin_nif(otros)
            _apuntar_descarte(anotar, cid, ruta, motivo_nif, codigo_nif)
            return "no es tuya"
        if ticket_sin_receptor(text, d):
            ticket = True   # los tickets no llevan el NIF del cliente: se guarda para revisar en vez de descartarlo
    if "error" in d: return d["error"]
    d["base"], d["iva"], d["total"] = num(d.get("base")), num(d.get("iva")), num(d.get("total"))
    d["irpf"] = num(d.get("irpf"))
    if d.get("recargo") not in (None, ""): d["recargo"] = num(d.get("recargo"))
    signo_irpf(d)                      # signo coherente con base/total (negativo en rectificativas)
    if xml:   # factura electrónica: datos estructurados, sin heurísticas de texto
        es_rect, ref_rect = bool(d["rectificativa"]), d.get("factura_rectificada")
    else:
        aplicar_impresos(d, text)
        d["numero"] = numero_impreso(d.get("numero"), text)
        es_rect, ref_rect = rectificativa(text, d["total"])
    if nombre is None:
        r = con.execute("SELECT nombre FROM clientes WHERE id=?", (cid,)).fetchone()
        nombre = r[0] if r else ""
    if xml:
        tipo = "ingreso" if limpia(d.get("emisor_nif")) == limpia(nif) else "gasto"
        d["motivo"] = "factura electrónica " + d["formato"]
    else:
        tipo = clasificar(d, nif, text, negocio, ruta, mi_nombre=nombre)
        if not prefiltro.lleva_nif(visto, nif):
            # tu NIF no sale en el documento (restaurada a mano, ticket): clasificar lo pone en tu lado, pero sería inventado
            for k in ("emisor_nif", "receptor_nif"):
                if limpia(d.get(k)) == limpia(nif): d[k] = ""
            d["sin_mi_nif"] = True
            d["motivo"] = ((d.get("motivo") or "") + "; tu NIF no aparece en la factura").lstrip("; ")
        limpiar_nombres(d)
        from core import reglas
        tipo = reglas.aplicar(con, cid, d, tipo, nif, nombre or "")   # lo que el usuario ya corrigió para esta otra parte
        if not d.get("por_regla") and tipo in ("ingreso", "gasto"):
            tipo = reglas.por_historial(con, cid, d, tipo, nif, nombre or "")   # o lo que ya confirmó de ella
        if tipo == "no_detectada":
            if forzar: tipo = "revisar"   # restaurar a mano: la regla no la vuelve a quitar
            else:
                _apuntar_descarte(anotar, cid, ruta, "La mandaste a No detectadas (según tus correcciones).", "segun_correcciones")
                return "descartada"
    if proveedor_conocido(text, nif): d["total"] = round(d["base"] + d["iva"], 2)
    codigo = None if xml else leer_qr(ruta)   # QR oficial (VeriFactu / TicketBAI) de la factura recibida: solo se lee
    if codigo:
        tipo, cambios_qr = aplicar_qr(d, codigo, tipo, nif, nombre)
        if cambios_qr: d["motivo"] = ((d.get("motivo") or "") + f"; corregido con el QR {codigo['fuente']} ({', '.join(cambios_qr)})").lstrip("; ")
    fecha = pd.to_datetime(d.get("fecha"), dayfirst=True, errors="coerce")
    anio, trim = (fecha.year, fecha.quarter) if pd.notna(fecha) else (None, None)
    if not forzar and anio and anio < config.scan_desde().year:
        _apuntar_descarte(anotar, cid, ruta, "Es anterior al periodo que revisamos.", "antigua")
        return "antigua"
    cuadra = cuadra_ok(d["base"], d["iva"], d["total"], d["irpf"], recargo=d.get("recargo") or None)
    n = ruta.name
    numero = str(d.get("numero") or "").strip()
    if not (xml or codigo):
        numero = _numero_con_serie(con, cid, d, numero)
    if numero.lower() in ("", "none", "null"):
        tipo, d["motivo"] = "revisar", "sin número de factura"
    if ticket: tipo, d["motivo"] = "revisar", TICKET_MOTIVO
    nf = no_es_factura(text, n)
    arch = None if (xml or codigo) else archivar_no_factura(text, d)
    modo = config.voto_ia_no_factura()
    if modo != "off" and not (xml or codigo): arch, nf = _votar(modo, n, d, text, leidos, arch, nf)
    if arch: tipo, d["motivo"] = "no_factura", arch   # seguro que no es una factura: a 'No son facturas', no a la bandeja
    elif nf: tipo, d["motivo"] = "revisar", nf
    elif tipo != "revisar": tipo = reglas_nif(d, tipo)
    regla = regla_ticket(con, cid, d.get("emisor_nif")) if ticket and not (arch or nf) else None
    if not forzar and tipo != "no_factura" and ya_registrada(con, cid, d.get("emisor_nif", ""), d.get("receptor_nif", ""), numero,
                     fecha.strftime("%Y-%m-%d") if pd.notna(fecha) else None, d["total"]):
        _apuntar_descarte(anotar, cid, ruta, "Es un duplicado de otra factura.", "duplicada")
        return "duplicada"   # la misma factura llegada por otra vía (p. ej. adjunto de Gmail y copia en Drive): no cuenta dos veces
    origen = origen or ("gmail" if n.startswith("gmail_") else "telegram" if n.startswith("tg_") else "imap" if n.startswith("imap_") else "outlook" if n.startswith("outlook_") else "drive")
    conf = confianza(d, cuadra, tipo)
    if regla:   # ticket sin su NIF de un proveedor del que el usuario ya dijo si es del negocio
        decision, quien = regla
        if decision == "negocio":
            conf = confianza_ticket(d)
            tipo, d["motivo"] = "gasto", f"{TICKET_NEGOCIO} (lo dijiste para {quien})" + nota_iva_ticket(ticket_a_gasto(d))                 + ("" if cuadra else "; comprueba el total: la base + IVA leídos no cuadraban")
        else:
            tipo, d["motivo"] = "descartar", f"{TICKET_PERSONAL} (lo dijiste para {quien})"
    if conf < CONF_MIN and text and not xml and tipo in ("ingreso", "gasto") and not d.get("por_regla"):
        conf = _segunda(ruta, text, nif, d, tipo, cuadra, conf)
    lectura = str(d.get("doble_lectura") or "")
    if lectura and lectura != "ok" and not (codigo and not set(lectura.replace("difiere:", "").replace(" ", "").split(",")) - {"numero", "fecha", "total", "emisor"}):
        # foto/escaneo cuyas dos lecturas no coinciden (y el QR no lo resuelve): nunca se aprueba sola
        conf = min(conf, 0.5)
        d["motivo"] = ((d.get("motivo") or "") + f"; doble lectura {lectura}").lstrip("; ")
    con.execute("""INSERT INTO facturas (hash,cliente_id,archivo,origen,tipo,fecha,anio,trimestre,emisor_nombre,
        emisor_nif,receptor_nif,base,iva,total,cuadra,motivo,revisada,numero,confianza,irpf,iva_desglose,
        rectificativa,factura_rectificada,file_hash,receptor_nombre,alta,por_regla)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?,?,?)""", (
        h, cid, n, origen, tipo,
        fecha.strftime("%Y-%m-%d") if pd.notna(fecha) else None, anio, trim,
        d.get("emisor_nombre", ""), d.get("emisor_nif", ""), d.get("receptor_nif", ""),
        d["base"], d["iva"], d["total"], int(cuadra), ("; ".join(x for x in (d.get("motivo", ""), d.get("motivo_importes", "")) if x)), numero, conf, d["irpf"],
        json.dumps(d["iva_desglose"]) if d.get("iva_desglose") else None, int(es_rect), ref_rect, h, (d.get("receptor_nombre") or "").strip() or None,
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), 1 if d.get("por_regla") else None))
    con.commit()
    fila_nueva = con.execute("SELECT rowid FROM facturas WHERE hash=? AND cliente_id=?", (h, cid)).fetchone()
    if fila_nueva:   # texto del propio documento para buscar (core.textos): PDF y hojas ya; fotos, en la sincronización
        from core import textos
        textos.al_guardar(con, cid, int(fila_nueva[0]), ruta, text, d)
    if anio and tipo not in ("revisar", "no_factura", "descartar"):
        storage.guardar_fichero(f"archivo/{int(cid)}/{anio}/T{trim}/{tipo}/{n}", ruta)
    return tipo

VOTOS: list | None = None   # tests/score_test.py lo pone a []: un registro por documento con el voto de la IA


def _votar(modo: str, n: str, d: dict, text: str, leidos: tuple, arch: str | None, nf: str | None) -> tuple[str | None, str | None]:
    """The AI's vote on what the document is, combined with the 'No son facturas' rules (core.motor.voto_no_factura).
    'log' only records it (logger 'pipeline', VOTOS) and returns the rules' (arch, nf) untouched; 'on' returns the combined ones."""
    voto = voto_ia(d)
    arch2, nf2 = voto_no_factura(arch, nf, voto, senales := senales_factura(d, text, leidos))
    estado = lambda a, f: "archivar" if a else "duda" if f else "nada"
    r = {"archivo": n, "modo": modo, "doc_type": d.get("doc_type"), "doc_conf": d.get("doc_conf"), "voto": voto[0] if voto else None,
         "conf": voto[1] if voto else None, "reglas": estado(arch, nf), "combinada": estado(arch2, nf2), "senales": senales,
         "motivo": arch2 or nf2 or ""}
    r["cambia"] = r["reglas"] != r["combinada"]
    logging.getLogger("pipeline").info("voto IA no-factura %s", json.dumps(r, ensure_ascii=False, default=str))
    if VOTOS is not None: VOTOS.append(r)
    return (arch2, nf2) if modo == "on" else (arch, nf)


DESCARTES = {"descartada", "no es tuya", "antigua", "formato no soportado"}
IA_SATURADA = "La IA está saturada ahora mismo: la leeremos sola en la próxima hora, no hace falta volver a enviarla."
GUARDADOS = ("ingreso", "gasto", "revisar", "no_factura", "descartar")   # tipos con los que procesar() guarda una fila


def _numeros_emisor(con, cid: int, emisor_nif) -> list[str]:
    """Últimos números de ese emisor en la cuenta (el NIF se compara normalizado). Vacío si no hay con quién comparar."""
    yo = limpia(emisor_nif)
    if not yo or yo == "SINNIF": return []
    try:
        filas = con.execute("""SELECT numero, emisor_nif FROM facturas
                               WHERE cliente_id=? AND tipo<>'no_factura' AND COALESCE(numero,'')!=''
                               ORDER BY rowid DESC LIMIT 800""", (int(cid),)).fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for num, en in filas:
        if limpia(en) == yo:
            out.append(num)
            if len(out) >= 40: break
    return out


def _numero_con_serie(con, cid: int, d: dict, numero: str) -> str:
    """Post-comprobación barata: F leída como P, O como 0, contra la serie que ese proveedor ya tiene. Sin otra llamada a la IA."""
    if numero.lower() in ("", "none", "null"): return numero
    nuevo = corregir_numero_ocr(numero, _numeros_emisor(con, cid, d.get("emisor_nif")))
    if nuevo != numero:
        d["numero"] = nuevo
        d["motivo"] = ((d.get("motivo") or "") + f"; número {numero} corregido a {nuevo} (serie del proveedor)").lstrip("; ")
    return nuevo


def regla_ticket(con, cid: int, emisor_nif) -> tuple[str, str] | None:
    """(decisión 'negocio'|'personal', nombre del proveedor) que el usuario recordó para los tickets sin su NIF de este
    proveedor (tabla reglas_proveedor), o None."""
    en = limpia(emisor_nif)
    if not nif_factura_valido(en): return None
    try:
        r = con.execute("SELECT decision, emisor_nombre FROM reglas_proveedor WHERE cliente_id=? AND emisor_nif=?", (int(cid), en)).fetchone()
    except sqlite3.OperationalError:   # BD de pruebas sin migrar (en la app, init_db siempre la crea)
        return None
    return (r[0], (r[1] or "").strip() or en) if r and r[0] in ("negocio", "personal") else None


def _num_norm(numero) -> str:
    return re.sub(r"\s+", "", str(numero or "")).upper()


def ya_registrada(con, cid: int, emisor_nif: str, receptor_nif: str, numero: str, fecha: str | None, total: float) -> bool:
    """¿Ya hay en la cuenta una factura con el mismo emisor, número y total? (sin número: mismo emisor, receptor,
    fecha y total). Así una factura que llega por Gmail y también está en Drive (ficheros distintos) cuenta una vez.
    Lo archivado en 'No son facturas' no cuenta: un albarán con el mismo número no tapa la factura que llega después."""
    n = _num_norm(numero)
    if n and n not in ("NONE", "NULL"):
        return con.execute("""SELECT 1 FROM facturas WHERE cliente_id=? AND emisor_nif=? AND abs(total-?)<0.02 AND tipo<>'no_factura'
                              AND REPLACE(UPPER(TRIM(numero)),' ','')=?""", (cid, emisor_nif or "", total, n)).fetchone() is not None
    return con.execute("""SELECT 1 FROM facturas WHERE cliente_id=? AND emisor_nif=? AND receptor_nif=? AND tipo<>'no_factura'
                          AND fecha IS ? AND abs(total-?)<0.02""", (cid, emisor_nif or "", receptor_nif or "", fecha, total)).fetchone() is not None


def releer(con, cid: int, rid: int) -> str:
    """Re-read a saved invoice with the current engine (e.g. after an improvement): same file, same source. The old row
    is hidden while the file is processed again (so it isn't taken for a copy of itself) and only deleted once a new row
    is saved; on any failure, or if the new reading discards it, the old row is restored unchanged.
    Returns the new type ('ingreso'/'gasto'/'revisar'/'no_factura'/'descartar'), the reason it wasn't replaced, or 'sin fichero'."""
    import tempfile
    row = con.execute("SELECT archivo, origen, anio, trimestre, tipo FROM facturas WHERE rowid=? AND cliente_id=?", (int(rid), int(cid))).fetchone()
    if not row: return "no existe"
    archivo, origen, anio, trim, tipo = row
    claves = [f"sync/{int(cid)}/{archivo}"] + ([f"archivo/{int(cid)}/{anio}/T{trim}/{tipo}/{archivo}"] if anio and trim else [])
    clave = next((k for k in claves if storage.existe(k)), None)
    if not clave: return "sin fichero"
    tmp = Path(tempfile.mkdtemp()) / archivo
    try:
        shutil.copyfile(storage.ruta_local(clave), tmp)
        con.execute("UPDATE facturas SET cliente_id=? WHERE rowid=? AND cliente_id=?", (-int(cid), int(rid), int(cid))); con.commit()
        try:
            r = procesar(tmp, con, cid, origen=origen, contar=False, anotar=False)   # releer no gasta ni choca con el cupo mensual
        except Exception:
            con.execute("UPDATE facturas SET cliente_id=? WHERE rowid=? AND cliente_id=?", (int(cid), int(rid), -int(cid))); con.commit()
            raise
        if r in GUARDADOS:
            con.execute("DELETE FROM facturas WHERE rowid=? AND cliente_id=?", (int(rid), -int(cid)))
        else:
            con.execute("UPDATE facturas SET cliente_id=? WHERE rowid=? AND cliente_id=?", (int(cid), int(rid), -int(cid)))
        con.commit()
        return r
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


def marcar_duplicados(con, cid: int) -> int:
    """Datos ya guardados: de cada grupo (mismo emisor, número y total) se queda una factura (la revisada por el
    usuario o, si no, la primera) y las demás pasan a 'duplicada', que no cuenta en totales ni modelos. Devuelve cuántas."""
    filas = con.execute("""SELECT rowid, emisor_nif, numero, total, revisada, archivo FROM facturas
                           WHERE cliente_id=? AND tipo IN ('ingreso','gasto','revisar') ORDER BY rowid""", (cid,)).fetchall()
    grupos: dict = {}
    for rid, em, num, tot, rev, arch in filas:
        n = _num_norm(num)
        if not n or n in ("NONE", "NULL"): continue
        grupos.setdefault((em or "", n, round(float(tot or 0), 2)), []).append((rid, bool(rev), arch))
    marcadas = 0
    for g in grupos.values():
        if len(g) < 2: continue
        queda = next((x for x in g if x[1]), g[0])
        for rid, _, _ in g:
            if rid == queda[0]: continue
            con.execute("UPDATE facturas SET tipo='duplicada', motivo=? WHERE rowid=? AND cliente_id=?",
                        (f"duplicada de {queda[2]}", rid, cid))
            marcadas += 1
    if marcadas: con.commit()
    return marcadas

RESTAURADA = "Restaurada desde No detectadas: revísala"


def guardar_para_revisar(cliente_id: int, path, origen: str = "upload") -> int:
    """Restaurar cuando la lectura no da una factura (falló la IA, no lo parece o ya estaba): la fila queda «por revisar» con
    los campos vacíos, para que el usuario los complete, y con su documento para verlo. Si ese mismo archivo ya es una
    factura de la cuenta, devuelve esa. Devuelve el rowid."""
    path = Path(path)
    h = hashlib.sha256(path.read_bytes()).hexdigest()
    c = db()
    try:
        ya = c.execute("SELECT rowid FROM facturas WHERE cliente_id=? AND (hash=? OR file_hash=?)", (int(cliente_id), h, h)).fetchone()
        if ya: return int(ya[0])
        local = storage.guardar_fichero(f"sync/{int(cliente_id)}/{origen}_{h[:8]}_{path.name}", path)
        c.execute("""INSERT INTO facturas (hash,cliente_id,archivo,origen,tipo,fecha,anio,trimestre,emisor_nombre,emisor_nif,receptor_nif,
            base,iva,total,cuadra,motivo,revisada,numero,confianza,irpf,file_hash,alta)
            VALUES (?,?,?,?,'revisar',NULL,NULL,NULL,'','','',0,0,0,0,?,0,'',0,0,?,?)""",
                  (h, int(cliente_id), Path(local).name, origen, RESTAURADA + ": no hemos podido leerla, completa los datos", h,
                   datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        c.commit()
        rid = int(c.execute("SELECT rowid FROM facturas WHERE hash=? AND cliente_id=?", (h, int(cliente_id))).fetchone()[0])
        from core import textos
        textos.al_guardar(c, int(cliente_id), rid, path, "", {})
        return rid
    finally:
        c.close()


def marcar_para_revisar(cliente_id: int, rid: int, leida: bool = True) -> None:
    """Una factura restaurada siempre queda por revisar (tipo 'revisar', sin revisar), con el aviso en el motivo."""
    c = db()
    try:
        r = c.execute("SELECT motivo FROM facturas WHERE rowid=? AND cliente_id=?", (int(rid), int(cliente_id))).fetchone()
        if not r: return
        motivo = str(r[0] or "")
        if leida and RESTAURADA not in motivo: motivo = (RESTAURADA + ("; " + motivo if motivo else ""))[:500]
        c.execute("UPDATE facturas SET tipo='revisar', revisada=0, motivo=? WHERE rowid=? AND cliente_id=?", (motivo, int(rid), int(cliente_id)))
        c.commit()
    finally:
        c.close()
    try:
        from core.datos import invalidate
        invalidate()
    except Exception:  # noqa: BLE001
        pass


def ingest_file(cliente_id: int, path, origen: str = "upload", con=None, forzar: bool = False) -> dict:
    """Ingesta de un fichero suelto (subida manual, etc.): dedupe por SHA-256 de los bytes, guarda en storage y procesa.
    forzar=True (recuperar una no detectada) no aplica el atajo del hash ni los filtros de descarte, y no gasta cupo.
    Devuelve {'estado': 'ok'|'duplicado'|'descartado'|'error', 'factura_id': int|None, 'duplicado': bool, 'motivo': str|None}."""
    propia = con is None
    con = con or db()
    res = lambda e, fid=None, m=None: {"estado": e, "factura_id": fid, "duplicado": e == "duplicado", "motivo": m}
    try:
        if es_demo(con, cliente_id): return res("descartado", m="cuenta demo de solo lectura")
        path = Path(path)
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        if not forzar and con.execute("SELECT 1 FROM facturas WHERE cliente_id=? AND (file_hash=? OR hash=?)", (cliente_id, h, h)).fetchone():
            if origen in ("drive", "gmail", "telegram"):
                try:
                    from core.no_detectadas import registrar_descartado
                    registrar_descartado(cliente_id, origen, path.name, "Ya estaba en Cuadrano (el mismo archivo).", "repetida", data=path.read_bytes())
                except Exception as e:  # noqa: BLE001
                    print("No detectadas: no se pudo apuntar", type(e).__name__, str(e)[:120])
            return res("duplicado", m="mismo fichero (SHA-256)")
        local = storage.guardar_fichero(f"sync/{int(cliente_id)}/{origen}_{h[:8]}_{path.name}", path)
        r = procesar(Path(local), con, cliente_id, origen=origen, contar=not forzar, forzar=forzar)
        if r in GUARDADOS:
            fila = con.execute("SELECT rowid FROM facturas WHERE hash=? AND cliente_id=?", (h, cliente_id)).fetchone()
            return res("ok", fila[0] if fila else None, r if r in ("revisar", "no_factura", "descartar") else None)
        if r in ("repetida", "duplicada"): return res("duplicado", m=r)
        motivo = ultimo_descarte()[1]   # «Sin NIF del titular.», «Es anterior al periodo…»: lo que se le dice al usuario
        return res("descartado" if r in DESCARTES else "error", m=(motivo.rstrip(".") if motivo and r in DESCARTES else r))
    except Exception as e:
        from core.ia_limites import LimiteIA
        from core.llm import IASaturada
        if isinstance(e, LimiteIA): return res("limite", m=str(e))   # límite de IA de la cuenta: mensaje para el usuario
        if isinstance(e, IASaturada):   # el fichero sigue en sync/<cid>/: la sincronización de cada hora lo vuelve a leer
            logging.getLogger("pipeline").warning("ingest_file %s: IA saturada, se reintenta en la próxima sincronización", Path(path).name)
            return res("pendiente", m=IA_SATURADA)
        logging.getLogger("pipeline").exception("ingest_file %s", Path(path).name)
        return res("error", m=type(e).__name__)   # sin detalles internos (rutas, SQL) hacia la UI/Telegram
    finally:
        if propia: con.close()

def paralelo() -> int:
    """Documentos a la vez por escaneo (env SCAN_PARALELO, 3; 1 en las pruebas). Casi todo el tiempo es esperar a la IA."""
    try: return max(1, int(os.getenv("SCAN_PARALELO") or ("1" if os.getenv("FACTURAS_TESTING") == "1" else "3")))
    except ValueError: return 3


MAX_NUEVOS_RUN = 150   # documentos nuevos procesados (LLM) por cliente y ejecución; el resto, en la siguiente


memoria_mb, memoria_alta = storage.memoria_mb, storage.memoria_alta   # también los usan las descargas de google_sync


def desde_gmail(c, cid: int):
    """Tras la primera sincronización completa, Gmail solo se busca desde la última (con 3 días de margen)."""
    from datetime import date, timedelta
    r = c.execute("SELECT last_sync_gmail FROM clientes WHERE id=?", (cid,)).fetchone()
    try: ultima = date.fromisoformat(str(r[0])[:10]) if r and r[0] else None
    except ValueError: ultima = None
    return max(config.scan_desde(), ultima - timedelta(days=3)) if ultima else config.scan_desde()

def olvidar_sync_gmail(c, cid: int) -> None:
    """Cuenta de Google nueva o desconectada: la próxima sincronización vuelve a buscar en toda la ventana."""
    c.execute("UPDATE clientes SET last_sync_gmail=NULL WHERE id=?", (int(cid),)); c.commit()

def ordenar_cola(pendientes: list[str], recientes: list[str]) -> list[str]:
    """Orden de lectura: primero lo reci\u00e9n bajado (Drive/Gmail ya lo devuelven del m\u00e1s nuevo al m\u00e1s antiguo) y despu\u00e9s el resto de
    pendientes de pasadas anteriores, en su orden de siempre (alfab\u00e9tico, sin fecha). `recientes` son nombres, `pendientes` claves."""
    por_nombre = {k.rsplit("/", 1)[-1]: k for k in pendientes}
    primeros = [por_nombre[n] for n in dict.fromkeys(recientes) if n in por_nombre]
    vistos = set(primeros)
    return primeros + [k for k in pendientes if k not in vistos]


def _avance(evento):
    """Progreso en vivo de la descarga: Drive y despues Gmail suman sobre el mismo contador. Devuelve (avance, siguiente);
    avance(fase, hechos, total, archivos) va a evento(fase, hechos, total, archivos) con total None y fase 'listing' hasta
    que se conoce el total (al terminar de listar Drive o la primera consulta de Gmail) y siguiente() deja lo de Drive como base de lo de Gmail."""
    base, ult, conocido = [0, 0, 0], [0, 0, 0], [False]
    def av(fase, hechos=0, total=None, archivos=None):
        if total is not None: conocido[0] = True; ult[0], ult[1] = hechos, total
        if archivos is not None: ult[2] = archivos
        if conocido[0] and fase == "listing": fase = "downloading"   # con total ya conocido, listar mas es seguir descargando
        t = None if total is None and not conocido[0] else base[1] + (total or 0)
        evento(fase, base[0] + hechos, t, base[2] + (archivos or 0))
    def siguiente():
        base[:] = [base[i] + ult[i] for i in range(3)]; ult[:] = [0, 0, 0]
    return av, siguiente


PREFIJOS_GRATIS = ("upload_", "email_", "imap_", "outlook_")   # plan Gratis: solo estos ficheros de sync/ se procesan

class Contadores:
    """Recuento de un escaneo por cuenta: escaneados (todo lo que se miró), facturas (guardadas), no_detectadas (agrupadas
    por motivo, con si costó IA), duplicadas, ya_procesadas (mismo archivo ya leído antes o descartado) y errores; y las
    llamadas a la IA y su coste. Se envía en vivo (avisar, como mucho cada 2 s) y queda en el resultado del escaneo."""
    def __init__(self, cid: int, avisar=None):
        from core import ia_limites
        self.cid, self.avisar, self.t = int(cid), avisar, 0.0
        self.ia0 = list(ia_limites.LLAMADAS_PROCESO.get(int(cid), [0, 0.0]))
        self.d = {"escaneados": 0, "facturas": 0, "no_detectadas": 0, "duplicadas": 0, "ya_procesadas": 0, "errores": 0,
                  "motivos": {}, "ia_llamadas": 0, "ia_coste": 0.0}

    def sumar(self, k: str, n: int = 1) -> None:
        self.d[k] += n; self.d["escaneados"] += n; self._avisar()

    def motivo(self, codigo, motivo, ia: bool) -> None:
        m = self.d["motivos"].setdefault(str(codigo or "descartada"), {"motivo": (motivo or "No se ha guardado como factura.").rstrip("."), "n": 0, "con_ia": 0})
        m["n"] += 1; m["con_ia"] += int(bool(ia))
        self.sumar("no_detectadas")

    def descarga(self, que: str, codigo=None, motivo=None) -> None:
        """Lo que Drive/Gmail resuelven al bajar (sin IA): ya_procesada, no_detectada (con motivo) o error."""
        if que == "ya_procesada": self.sumar("ya_procesadas")
        elif que == "no_detectada": self.motivo(codigo, motivo, False)
        else: self.sumar("errores")

    def resultado(self, t: str, codigo, motivo, ia: bool) -> None:
        if t in ("ingreso", "gasto", "revisar"): self.sumar("facturas")
        elif t == "repetida": self.sumar("ya_procesadas")
        elif t == "duplicada": self.sumar("duplicadas")
        elif t in ("no_factura", "descartar"): self.motivo("no_es_factura" if t == "no_factura" else "ticket_personal",
                                                         "No es una factura" if t == "no_factura" else "Ticket que no es del negocio", ia)
        else: self.motivo(codigo or t.replace(" ", "_"), motivo or t, ia)

    def _ia(self) -> None:
        from core import ia_limites
        ahora = ia_limites.LLAMADAS_PROCESO.get(self.cid, [0, 0.0])
        self.d["ia_llamadas"], self.d["ia_coste"] = int(ahora[0] - self.ia0[0]), round(float(ahora[1] - self.ia0[1]), 4)

    def _avisar(self, forzar: bool = False) -> None:
        if not self.avisar or (not forzar and time.time() - self.t < 2): return
        self.t = time.time(); self._ia()
        try: self.avisar(self.copia())
        except Exception: pass  # noqa: BLE001

    def copia(self) -> dict:
        self._ia()
        return {**self.d, "motivos": {k: dict(v) for k, v in self.d["motivos"].items()}}

    def cerrar(self) -> None:
        self._avisar(forzar=True)


def sincronizar(c, solo: int | None = None, log=print, parar=None, ceder: float = 0.0, progreso=None, manual: bool | None = None) -> dict:
    """Sincroniza Gmail/Drive y el correo IMAP y procesa los ficheros de todos los clientes (o solo del cid indicado).
    Devuelve {cid: {"procesados": n, "error": str|None, "imap": estado}}; un fallo en un cliente (o en su correo IMAP) no
    detiene a los demás. Con el escaneo de Google apagado (config.escaneo_google) solo se miran los clientes con el correo
    IMAP conectado; en local, SIN_SYNC=1 procesa lo ya descargado sin ir a Google."""
    from core import imap_sync
    if manual is None: manual = solo is not None   # «Escanear ahora» de una cuenta; la pasada de cada hora pasa manual=False
    google = config.sin_sync() or config.escaneo_google()
    evento = getattr(progreso, "evento", None)   # opcional: progreso.evento(fase, hechos, total, archivos) (fase y ficheros en vivo)
    guardadas = getattr(progreso, "guardadas", None)   # opcional: progreso.guardadas(n) con las facturas nuevas guardadas hasta ahora (en vivo)
    avisar_contadores = getattr(progreso, "contadores", None)   # opcional: progreso.contadores(dict) con el recuento en vivo (ver Contadores)
    imap = set(imap_sync.cuentas(c, solo))
    if not google and not imap:
        log("escaneo de Gmail/Drive en pausa (GOOGLE_SCAN) y ningún correo IMAP conectado: solo los documentos pendientes")
    res = {}
    for cid, nombre, nif, negocio, token in clientes(c, solo):
        if parar and parar(): break   # tiempo máximo o cancelado: se corta y sigue en la próxima ejecución
        if not google and cid not in imap and not storage.listar(f"sync/{int(cid)}"): continue   # nada pendiente de leer
        r = res[cid] = {"procesados": 0, "nuevas": 0, "error": None}   # nuevas: filas guardadas en esta pasada
        cont = Contadores(cid, avisar_contadores); r["contadores"] = cont.d   # el dict (JSON), no el objeto: /sync lo devuelve tal cual
        tratados: set = set(); ya0: set = set(); parada = [False]; est = {"hechos": 0, "total": 0}   # procesado al bajar: la pasada final no lo repite
        nuevos: list = []   # lo reci\u00e9n bajado en esta pasada, de m\u00e1s reciente a m\u00e1s antiguo
        n_hilos = paralelo(); mx = _threading.Lock()
        pool = __import__("concurrent.futures", fromlist=["ThreadPoolExecutor"]).ThreadPoolExecutor(n_hilos) if n_hilos > 1 else None
        futuros: list = []

        def lanzar(k: str, final: bool = False) -> bool:
            """En serie (n_hilos=1) o al pool, con una copia del contexto (límites de IA de la cuenta) por documento."""
            if pool is None: return tratar(k, final)
            if parada[0] or (parar and parar()): parada[0] = True; return True
            import contextvars
            futuros.append(pool.submit(contextvars.copy_context().run, tratar, k, final)); return False

        def esperar() -> None:
            for f in list(futuros):
                try:
                    if f.result(): parada[0] = True
                except Exception as e:  # noqa: BLE001
                    log("cliente", cid, "-> fallo en paralelo:", type(e).__name__, flush=True); logging.getLogger("pipeline").exception("escaneo en paralelo")
            futuros.clear()

        def tratar(k: str, final: bool = False) -> bool:
            """Procesa un fichero de sync/ (el mismo ingreso y commit de siempre). True = parar todo: cancelado, tiempo, tope de
            documentos, memoria o l\u00edmite de IA/facturas (queda pendiente para la pr\u00f3xima ejecuci\u00f3n)."""
            if parar and parar(): r["pendientes"] = True; return True
            if parada[0] and pool is not None: return True
            if r["procesados"] >= MAX_NUEVOS_RUN or memoria_alta():
                r["pendientes"] = True
                log("cliente", cid, "pausa:", "tope de documentos" if r["procesados"] >= MAX_NUEVOS_RUN else f"memoria {memoria_mb():.0f} MB",
                    "- sigue en la pr\u00f3xima ejecuci\u00f3n"); return True
            ruta = storage.ruta_local(k)
            log("...", ruta.name, flush=True)
            listo = False
            con = c if pool is None else db()   # en paralelo, cada documento con su conexión (del pool)
            try:
                t = procesar(ruta, con, cid, nif, negocio, nombre); log(ruta.name, "->", t); listo = True
                if con is not c: con.commit()
                with mx:
                    r["procesados"] += 1; r["nuevas"] += t in GUARDADOS
                    cont.resultado(t, *ultimo_descarte())
                    if guardadas and t in GUARDADOS: guardadas(sum(x["nuevas"] for x in res.values()))   # cada fila guardada cuenta ya, no al final
                if t in DESCARTES or t in ("duplicada", "repetida"):   # no es factura tuya o ya la tienes: se borra y no se vuelve a bajar
                    storage.marcar_descartado(k); storage.borrar(k)
            except Exception as e:
                from core.ia_limites import LimiteIA
                from core.llm import IASaturada
                if isinstance(e, LimiteIA):
                    r["pendientes"] = True; log("cliente", cid, "l\u00edmite:", e); return True   # IA o tope mensual de facturas
                if isinstance(e, IASaturada):   # sin insistir: el resto, en la pr\u00f3xima ejecuci\u00f3n
                    r["pendientes"] = True; log("cliente", cid, "IA saturada: sigue en la pr\u00f3xima ejecuci\u00f3n", flush=True); return True
                log(ruta.name, "-> ERROR", e); listo = True
                with mx: cont.sumar("errores")
            finally:
                if con is not c:
                    try: con.close()
                    except Exception: pass  # noqa: BLE001
                storage.soltar(k); gc.collect()   # pdfminer deja grafos grandes entre documentos
                if listo:
                    with mx:
                        est["hechos"] += 1
                        if final and progreso: progreso(est["hechos"], est["total"])
                if ceder: time.sleep(ceder)   # deja respirar a la API (mismo proceso, mismo GIL) entre documentos
            return False

        def alnuevo(nombre: str) -> None:
            """Cada fichero que Drive/Gmail acaba de bajar se procesa al momento (as\u00ed, cancelar a mitad conserva lo hecho).
            Mismo orden de bajada (m\u00e1s reciente primero); lo no admitido (plan Gratis) o ya procesado espera a la pasada final."""
            if parada[0] or nombre in tratados or nombre in ya0: return
            try:
                if "pro" not in est:
                    from core.google_oauth import es_pro
                    est["pro"] = es_pro(c, cid)
                if not est["pro"] and not nombre.startswith(PREFIJOS_GRATIS): return
                tratados.add(nombre)
                if lanzar(f"sync/{int(cid)}/{nombre}"): parada[0] = True
            except Exception as e:  # noqa: BLE001  (nunca rompe la descarga: lo que no se procese aqu\u00ed lo hace la pasada final)
                tratados.discard(nombre); log("cliente", cid, "-> no se pudo procesar al bajarlo:", type(e).__name__, flush=True)
            try: c.commit()   # sin transacci\u00f3n abierta mientras se baja el siguiente fichero (minutos)
            except Exception: pass  # noqa: BLE001

        def detener() -> bool:
            return parada[0] or bool(parar and parar())

        try:
            try:
                from core import no_detectadas
                no_detectadas.purgar(cid)   # No detectadas: a los 30 d\u00edas se borran la fila y la copia, aunque el usuario no abra la pesta\u00f1a
            except Exception as e:  # noqa: BLE001
                log("cliente", cid, "-> no se pudo purgar No detectadas:", type(e).__name__, flush=True)
            if cid in imap and (manual or imap_sync.toca_auto(c, cid)):   # Gratis: la pasada de cada hora, una vez por semana
                r["imap"] = imap_sync.sincronizar_cliente(c, cid, log=log)["estado"]   # nunca lanza: cada cuenta va aislada
            from core.google_oauth import toca_escanear
            if google and not config.sin_sync() and toca_escanear(c, cid, manual=manual):   # Pro, conectado, su hora
                fallos: list = []   # fases de Google que fallaron: el resto y lo ya descargado se procesan igualmente
                def fallo(fase: str, e: Exception) -> None:
                    try: c.rollback()
                    except Exception: pass  # noqa: BLE001
                    fallos.append((fase, type(e).__name__))
                    log("cliente", cid, "->", fase, "ha fallado:", type(e).__name__, str(e)[:200], flush=True)   # tipo y mensaje, sin tokens ni contenido
                def terminar(fase: str, res_f) -> None:
                    # fase completa: se marca como sincronizada. Cancelada, con el tiempo agotado o parada a medias (memoria):
                    # NO se marca, para que el próximo escaneo vuelva a cubrir lo más antiguo (last_sync_gmail lo acortaría)
                    if (parar and parar()) or not getattr(res_f, "completo", True):
                        log(fase.capitalize(), "incompleto: no se marca como sincronizado", flush=True); return
                    marcar_sync(c, cid, fase); log(fase.capitalize(), "listo", flush=True)
                creds = None
                try:
                    creds = login(token, cid=cid, con=c)
                    c.commit()   # sin transaccion abierta mientras se baja de Drive/Gmail (minutos): no retiene nada en la BD
                except Exception as e: fallo("login", e)
                if creds is not None:
                    con_drive = any("drive" in s for s in (creds.scopes or []))
                    ya0.update(x[0] for x in c.execute("SELECT archivo FROM facturas WHERE cliente_id=?", (cid,)).fetchall())
                    kw = {"parar": detener, "alnuevo": alnuevo, "contar": cont.descarga}   # cancelar corta entre ficheros y lotes de Drive/Gmail
                    if evento: av, sig = _avance(evento); kw["avance"] = av; evento("listing", 0, None, 0)
                    if con_drive:
                        try: res_d = sync_drive(creds, cid, nif, **kw) or []; nuevos += res_d; terminar("drive", res_d)
                        except Exception as e: fallo("drive", e)   # Gmail y la cola siguen
                    if evento: sig()
                    if not detener():
                        try: res_g = sync_gmail(creds, cid, nif, desde=desde_gmail(c, cid), **kw) or []; nuevos += res_g; terminar("gmail", res_g)
                        except Exception as e: fallo("gmail", e)
                if fallos:
                    r["fases_error"] = list(dict.fromkeys(f for f, _ in fallos))   # 'login' | 'drive' | 'gmail'
                    r["error"] = "google" if cid in imap else fallos[0][1]
                    if cid in imap: log("cliente", cid, "-> Google no disponible; se leen los adjuntos del correo IMAP", flush=True)
            esperar()   # lo que se estaba leyendo al bajar, antes de la pasada final
            ya = {x[0] for x in c.execute("SELECT archivo FROM facturas WHERE cliente_id=?", (cid,)).fetchall()}   # una consulta, no una por fichero
            pend = [k for k in storage.listar(f"sync/{int(cid)}") if k.rsplit("/", 1)[-1] not in ya and k.rsplit("/", 1)[-1] not in tratados]   # ya procesado (antes o al bajarlo): ni se lee otra vez
            from core.google_oauth import es_pro
            if not es_pro(c, cid):   # plan Gratis: Gmail/Drive/Telegram en pausa; sus ficheros esperan en sync/ (no se borran) hasta que vuelva a ser Pro
                pend = [k for k in pend if k.rsplit("/", 1)[-1].startswith(PREFIJOS_GRATIS)]   # lo de Gmail (gmail_), Telegram y Drive (sin prefijo) espera
            cola = [] if parada[0] else ordenar_cola(pend, nuevos)   # si se par\u00f3 al bajar (cancelado, tope, IA), el resto queda pendiente en sync/
            est["total"] = len(cola)
            if evento and not parada[0]: evento("processing", 0, len(cola), len(cola))
            if progreso and not parada[0]: progreso(0, len(cola))   # desde aqu\u00ed se conoce el total (mientras se lista Drive/Gmail, total = None)
            for k in cola:
                if lanzar(k, final=True): break
            esperar()
            cont.cerrar()
            r["contadores"] = cont.copia()   # con la IA al día
            if r["procesados"]:
                r["duplicadas"] = marcar_duplicados(c, cid)   # red de seguridad: dos copias que entraran a la vez (subida + sync)
            if not parada[0] and not (parar and parar()):   # texto para buscar de lo que aún no lo tiene (fotos y facturas antiguas)
                try:
                    from core import textos
                    # escaneo manual: solo lo que sale sin IA (no alarga el escaneo); la pasada de cada hora transcribe también fotos
                    textos.huerfanos(c, cid); r["textos"] = textos.rellenar(c, cid, max_ia=0 if manual else None)
                except Exception as e:  # noqa: BLE001  (la IA saturada o sin presupuesto: sigue en la próxima pasada)
                    try: c.rollback()
                    except Exception: pass  # noqa: BLE001
                    log("cliente", cid, "-> textos para buscar: sigue en la próxima pasada:", type(e).__name__, flush=True)
        except Exception as e:
            r["error"] = type(e).__name__
            log("cliente", cid, "-> ERROR", type(e).__name__, flush=True)
        finally:
            if pool is not None:
                esperar(); pool.shutdown(wait=True)
    return res

def cuentas_a_la_vez() -> int:
    """Cuentas a la vez en la pasada de cada hora (env SYNC_CUENTAS_PARALELO, 4; 1 en las pruebas)."""
    try: return max(1, int(os.getenv("SYNC_CUENTAS_PARALELO") or ("1" if os.getenv("FACTURAS_TESTING") == "1" else "4")))
    except ValueError: return 4


def _avisar(c, cid: int, res: dict, inicio: float) -> None:
    """Tras la pasada automática de una cuenta: aviso en la app y correo si entraron facturas nuevas (core.avisos)."""
    r = (res or {}).get(cid) or (res or {}).get(int(cid)) or {}
    if r.get("nuevas"):
        from core import avisos
        avisos.tras_escaneo(c, int(cid), int(r["nuevas"]), inicio, manual=False)


def sincronizar_todos(c, log=print, parar=None) -> dict:
    """Pasada de cada hora para todas las cuentas: varias a la vez (cada una con su conexión y sus documentos en paralelo;
    las llamadas a la IA comparten el tope del proceso, core.llm), empezando por las que llevan más tiempo sin escanear,
    para que con muchas cuentas ninguna se quede siempre la última. parar() corta entre documentos: lo que falte, la hora
    siguiente. Un fallo en una cuenta no para a las demás. Mismo resultado que sincronizar(): {cid: {...}}."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor
    filas = c.execute("SELECT id, last_sync FROM clientes").fetchall()
    ids = [int(i) for i, _ in sorted(filas, key=lambda f: (f[1] is not None, str(f[1] or "")))]   # nunca escaneadas primero
    c.commit()
    n = cuentas_a_la_vez()
    if n <= 1 or len(ids) <= 1:
        res = {}
        for cid in ids:
            if parar and parar(): break
            inicio = time.time()
            r1 = sincronizar(c, solo=cid, log=log, parar=parar, manual=False); res.update(r1)
            _avisar(c, cid, r1, inicio)
        return res
    res, mx = {}, _threading.Lock()

    def una(cid: int) -> None:
        if parar and parar(): return
        con = db()
        try:
            inicio = time.time()
            r = sincronizar(con, solo=cid, log=log, parar=parar, manual=False)
            with mx: res.update(r)
            _avisar(con, cid, r, inicio)
        except Exception as e:  # noqa: BLE001
            log("cliente", cid, "-> ERROR", type(e).__name__, flush=True)
            with mx: res[cid] = {"procesados": 0, "nuevas": 0, "error": type(e).__name__}
        finally:
            try: con.close()
            except Exception: pass  # noqa: BLE001
    with ThreadPoolExecutor(n, thread_name_prefix="sync-cuenta") as ex:
        list(ex.map(lambda cid: contextvars.copy_context().run(una, cid), ids))
    return res


# ---------- Sincronizar ahora (por usuario, desde la web) ----------
SYNC_MANUAL_SEG = 300
_EN_CURSO: set = set()

def sincronizar_ahora(cliente_id: int, forzar: bool = False) -> dict:
    """Lanza en segundo plano la sincronización de un cliente. Máx. una cada 5 min por cliente (forzar=True la salta,
    p.ej. justo tras enlazar Google o el correo IMAP). Devuelve {'estado': 'iniciada'|'en_curso'|'espera'|'demo'|'pausado',
    'segundos': n}; 'pausado' si el escaneo de Google está apagado y no hay correo IMAP conectado."""
    import threading, time
    from core import imap_sync
    cid = int(cliente_id)
    con = db()
    try:
        if not config.escaneo_google() and not imap_sync.cuentas(con, cid): return {"estado": "pausado", "segundos": 0}
        if es_demo(con, cid): return {"estado": "demo", "segundos": 0}
        if cid in _EN_CURSO: return {"estado": "en_curso", "segundos": 0}
        con.execute("CREATE TABLE IF NOT EXISTS sync_manual (cliente_id INTEGER PRIMARY KEY, ts REAL NOT NULL)")
        r = con.execute("SELECT ts FROM sync_manual WHERE cliente_id=?", (cid,)).fetchone()
        falta = int(SYNC_MANUAL_SEG - (time.time() - r[0])) if r else 0
        if falta > 0 and not forzar: return {"estado": "espera", "segundos": falta}
        con.execute("DELETE FROM sync_manual WHERE cliente_id=?", (cid,))
        con.execute("INSERT INTO sync_manual (cliente_id, ts) VALUES (?,?)", (cid, time.time())); con.commit()
    finally:
        con.close()
    _EN_CURSO.add(cid)
    def _run():
        c = db()
        try: sincronizar(c, solo=cid, log=lambda *a, **k: None)
        finally: c.close(); _EN_CURSO.discard(cid)
    threading.Thread(target=_run, daemon=True).start()
    return {"estado": "iniciada", "segundos": 0}

def ultima_sincronizacion(cliente_id: int) -> str | None:
    """Para la UI: ISO UTC de la última sincronización del cliente (cualquier fuente), o None."""
    con = db()
    try:
        r = con.execute("SELECT last_sync FROM clientes WHERE id=?", (int(cliente_id),)).fetchone()
        return r[0] if r and r[0] else None
    finally: con.close()

if __name__ == "__main__":
    import sys
    c = db()
    solo = int(sys.argv[sys.argv.index("--cliente-id") + 1]) if "--cliente-id" in sys.argv else None
    sincronizar(c, solo)


def crear_enlace_telegram(cliente_id: int) -> str | None:
    """Enlace t.me/<bot>?start=<código> para vincular Telegram; None si falta TELEGRAM_BOT_USERNAME."""
    import config
    user = config.telegram_bot_username()
    if not user: return None
    con = db()
    try:
        if es_demo(con, cliente_id): return None
        return f"https://t.me/{user}?start={codigo_telegram(con, cliente_id)}"
    finally: con.close()

def url_grupo_telegram(url: str | None) -> str | None:
    """Mismo código, para añadir el bot a un grupo: t.me/<bot>?startgroup=<código>. None si el enlace no es ?start=."""
    if not url or "?start=" not in url: return None
    return url.replace("?start=", "?startgroup=", 1)

def telegram_vinculado(cliente_id: int) -> bool:
    """True si el cliente tiene algún chat de Telegram vinculado."""
    con = db()
    try: return con.execute("SELECT 1 FROM telegram_chats WHERE cliente_id=?", (cliente_id,)).fetchone() is not None
    finally: con.close()

def telegram_detalle(cliente_id: int) -> str:
    """Texto de Fuentes. Un chat_id negativo es un grupo (Telegram). El chat privado y el grupo son la misma cuenta."""
    con = db()
    try: ids = [int(r[0]) for r in con.execute("SELECT chat_id FROM telegram_chats WHERE cliente_id=?", (int(cliente_id),))]
    finally: con.close()
    if not ids: return "Sin vincular"
    grupo, chat = any(i < 0 for i in ids), any(i >= 0 for i in ids)
    if grupo and chat: return "Chat y grupo vinculados"
    if grupo: return "Grupo vinculado"
    return "Vinculado"


def direccion_reenvio(cliente_id: int) -> str | None:
    """Dirección de reenvío del cliente; None hasta que el buzón esté activo (INBOUND_EMAIL_SECRET) o en la demo."""
    import config
    if not config.inbound_email_secret(): return None
    c = db()
    try: nif = (c.execute("SELECT nif FROM clientes WHERE id=?", (int(cliente_id),)).fetchone() or [None])[0]
    finally: c.close()
    if not nif: return None   # sin NIF/CIF no hay dirección: no se leería nada de lo que llegue
    from core.inbound_email import direccion_email
    return direccion_email(cliente_id)

