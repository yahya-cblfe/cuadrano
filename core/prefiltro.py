"""Filtro de texto antes de la IA (gratis): lo que claramente no es una factura del titular no llega a la IA.

Regla del NIF: una factura cuenta solo si lleva el NIF/CIF del titular de la cuenta (normalizado: sin guiones, puntos ni
espacios, con o sin «ES») como emisor o receptor. Si no lo lleva, va a No detectadas con el motivo «Sin NIF del titular»
o, si el documento tiene NIF de otras partes (emisor y receptor que no son el titular), «NIF distinto al del titular».
Decide el NIF, no el nombre.

Solo se decide sin IA cuando el documento trae texto (PDF con capa de texto, hojas): un escaneo o una foto sin texto no
se puede juzgar aquí y lo lee la IA (y después core.pipeline aplica la misma regla con lo leído). Los tickets / facturas
simplificadas no llevan el NIF del cliente: no se descartan aquí; la IA los lee y quedan «por revisar» (su IVA solo se
deduce con factura completa).

Motivos y coste (también en el resumen del escaneo):
- sin IA: mas_de_10_paginas, demasiado_grande, plantilla, no_parece_factura, sin_nif_titular, nif_distinto (con texto),
  repetida (mismo archivo), ya procesada.
- con IA: los mismos sin_nif_titular / nif_distinto de fotos y escaneos, duplicada (misma factura por otra vía), antigua,
  y las facturas que sí se guardan."""
import re
import unicodedata
from pathlib import Path

MIN_TEXTO = 40   # menos caracteres: escaneo o foto dentro de un PDF; no se juzga sin IA
PAGINAS = 3      # la cabecera de una factura (NIF, fecha, totales) está en las primeras páginas
MAX_PAGINAS = 10
_KW_FACTURA = re.compile(r"\b(FACTURA|INVOICE|FACTURE|RECHNUNG|FATTURA|FATURA|RECIBO|RECEIPT|TICKET|ABONO|RECTIFICATIVA)\b")
_KW_IMPUESTO = re.compile(r"\b(IVA|VAT|TVA|MWST|IGIC|IMPUESTOS?|TAX|BASE IMPONIBLE|SUBTOTAL)\b")
_KW_TOTAL = re.compile(r"\b(TOTAL|IMPORTE|AMOUNT|SUMA|A PAGAR|BETRAG|DUE)\b")
_IMPORTE = re.compile(r"\d[\d.,]*[.,]\d{2}(?!\d)")
_TICKET = re.compile(r"FACTURA SIMPLIFICADA|\bTICKET\b|IVA INCLUIDO|IMPUESTOS INCLUIDOS|\bTPV\b|DATAFONO|\bCAMBIO\b.*\bEFECTIVO\b|\bEFECTIVO\b.*\bCAMBIO\b")
# «Factura» y un número cerca, o base e IVA: no se tira aunque el título diga otra cosa.
_FACTURA_NUM = re.compile(r"\b(?:FACTURA|FRA|INVOICE|FACTURE|RECHNUNG|FATTURA|FATURA)\b.{0,40}\d")
_NUM_FACTURA = re.compile(r"\b(?:N[ºO.]|NUM(?:ERO)?|NUMBER)\W{0,8}(?:DE\W+){0,2}(?:FACTURA|FRA|INVOICE)\b.{0,24}\d")
_BASE = re.compile(r"\bBASE(?:\s+IMPONIBLE)?\b")
# Solo la cabecera. Un «según contrato» al pie de una factura no la convierte en contrato.
_CLARO = re.compile(r"\b(?:NOMINA|RECIBO DE SALARIOS|LIQUIDACION DE HABERES|EXTRACTO|PRESUPUESTO|PROFORMA|"
                    r"ALBARAN|NOTA DE ENTREGA|CONTRATO|CATALOGO|CATALOGUE|NEWSLETTER|BOLETIN|POLIZA|"
                    r"CERTIFICADO|MODELO 303|MODELO 130)\b")
PAGINAS_CATALOGO = 8
MOTIVOS = {"sin_nif_titular": "Sin NIF del titular.", "nif_distinto": "NIF distinto al del titular.",
           "no_parece_factura": "No parece una factura.", "mas_de_10_paginas": "Tiene más de 10 páginas.",
           "imagen_correo": "Parece un logo, una firma o una imagen del correo.",
           "ya_descartada": "Ya se descartó antes (el mismo archivo)."}
# Imágenes basura (logos, firmas, iconos de redes, píxeles de seguimiento): solo con certeza, nunca por la duda
IMG_MIN_BYTES = 30 * 1024   # por debajo, y con el lado corto < IMG_LADO_PEQUENO px: logo o firma
IMG_LADO_PEQUENO = 500
IMG_LADO_MINIMO = 150       # por debajo (sea cual sea el peso) no se lee una factura
IMG_NOMBRE_MAX_BYTES = 200 * 1024
_NOMBRE_BASURA = re.compile(r"(?:^|[_\-\s.])(image0\d{2}|logo|banner|firma|signature|icono?|spacer|pixel|facebook|twitter|linkedin|instagram|"
                            r"whatsapp|youtube)[\w\-]*\.(png|jpe?g|gif|bmp|webp)$", re.I)
MIN_TEXTO_ESCANEO = 200     # página PDF cubierta por una imagen y con menos texto que esto: escaneo (la capa de texto no es fiable)


def _mayus(s: str) -> str:
    return unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()


def _compacto(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _mayus(s))


def lleva_nif(texto: str, nif: str) -> bool:
    """¿Sale el NIF del titular en el texto? Normalizado: «B-12.345.674», «ES B12345674» y «b12345674» valen; un DNI con el
    0 inicial también sin él."""
    from core.motor import limpia
    n = limpia(nif)
    if not n: return False
    c = _compacto(texto)
    return n in c or (n.startswith("0") and n.lstrip("0") in c and len(n.lstrip("0")) >= 7)


def otros_nifs(texto: str, nif: str) -> set:
    """NIF/CIF/NIE (y NIF-IVA de la UE) válidos del texto que no son el del titular."""
    from core.motor import limpia, nif_factura_valido, nifs_texto, vats_ue_texto
    t = _mayus(texto)
    mio = limpia(nif)
    return {x for x in nifs_texto(t) + vats_ue_texto(t) if x != mio and nif_factura_valido(x)}


def parece_factura(texto: str, hoja: bool = False) -> bool:
    """Palabras de factura y un importe con céntimos. En una hoja de cálculo el importe es un número de celda (580.8, 480):
    no se exige escrito con dos decimales (antes eso descartaba casi toda factura en xlsx como «No parece una factura»)."""
    T = _mayus(texto)
    return (hoja or bool(_IMPORTE.search(T))) and bool(_KW_FACTURA.search(T) or (_KW_IMPUESTO.search(T) and _KW_TOTAL.search(T)))


def es_ticket(texto: str) -> bool:
    return bool(_TICKET.search(_mayus(texto)))


def senales_fuertes(texto: str) -> bool:
    """No se puede tirar ni con la criba barata: factura con número, base e IVA, o ticket."""
    if not (texto or "").strip():
        return False
    if es_ticket(texto):
        return True
    T = _mayus(texto)
    if _FACTURA_NUM.search(T) or _NUM_FACTURA.search(T):
        return True
    return bool(_BASE.search(T) and _KW_IMPUESTO.search(T) and len(_IMPORTE.findall(T)) >= 2)


def senales_factura(texto: str) -> bool:
    """Señales del encargo: las fuertes, o un NIF junto a un total. Si hay alguna, el prefiltro no descarta."""
    if senales_fuertes(texto):
        return True
    if not (texto or "").strip():
        return False
    T = _mayus(texto)
    if not (_KW_TOTAL.search(T) and _IMPORTE.search(T)):
        return False
    from core.motor import nifs_texto, vats_ue_texto
    return bool(nifs_texto(T) or vats_ue_texto(T))


def claro_no_factura(texto: str, paginas: int | None = None) -> bool:
    """Nómina, extracto, presupuesto, albarán, contrato o catálogo en la cabecera, y ninguna señal de factura.
    El número de páginas solo no descarta: una factura puede tener 8 o 9, y a partir de 10 ya se tira antes.
    Ante la duda, False."""
    if not texto or len(texto.strip()) < MIN_TEXTO or senales_factura(texto):
        return False
    if paginas and paginas >= PAGINAS_CATALOGO and not _CLARO.search(_mayus(texto)[:500]):
        return False
    return bool(_CLARO.search(_mayus(texto)[:500]))


def decidir(texto: str, nif: str, hoja: bool = False, paginas: int | None = None) -> tuple[str, str] | None:
    """(código, motivo) si el texto basta para descartar sin IA; None si hay que leerlo (con la IA)."""
    if not texto or len(texto.strip()) < MIN_TEXTO: return None          # escaneo/foto: lo lee la IA
    if claro_no_factura(texto, paginas): return "no_parece_factura", MOTIVOS["no_parece_factura"]
    # NIF (o NIF-IVA) junto a un total: puede ser factura aunque no diga «factura». No se tira.
    if not parece_factura(texto, hoja) and not senales_factura(texto):
        return "no_parece_factura", MOTIVOS["no_parece_factura"]
    if lleva_nif(texto, nif): return None                                # factura con el NIF del titular: a la IA
    if es_ticket(texto): return None                                     # ticket: sin NIF del cliente por definición
    return motivo_sin_nif(otros_nifs(texto, nif))


def motivo_sin_nif(otros) -> tuple[str, str]:
    """Con NIF de otras dos partes (emisor y receptor): «NIF distinto»; si no, «Sin NIF del titular»."""
    return ("nif_distinto", MOTIVOS["nif_distinto"]) if len(set(otros)) >= 2 else ("sin_nif_titular", MOTIVOS["sin_nif_titular"])


def dimensiones(ruta) -> tuple[int, int] | None:
    try:
        from core.imagenes import abrir   # solo formatos admitidos y con tope de píxeles
        with abrir(ruta) as im: return im.size
    except Exception:  # noqa: BLE001  (sin Pillow o imagen rara: no se sabe, no se descarta)
        return None


def imagen_basura(ruta) -> tuple[str, str] | None:
    """Logo, firma o imagen del cuerpo de un correo (sin IA): diminuta, o pequeña y ligera, o con nombre de logo/firma
    (image001.png, logo.jpg...) y poco peso. None si no es imagen o si hay duda."""
    from core import formatos
    ruta = Path(ruta)
    if formatos.ext(ruta) not in formatos.IMG_EXT: return None
    try: tam = ruta.stat().st_size
    except OSError: return None
    dim = dimensiones(ruta)
    lado = min(dim) if dim else None
    basura = ("imagen_correo", MOTIVOS["imagen_correo"])
    if lado is not None and (lado < IMG_LADO_MINIMO or (tam < IMG_MIN_BYTES and lado < IMG_LADO_PEQUENO)): return basura
    if _NOMBRE_BASURA.search(ruta.name) and tam < IMG_NOMBRE_MAX_BYTES and lado is not None and lado < 1000: return basura
    return None


def inline_basura(parte, nombre: str, datos: bytes) -> bool:
    """Parte de un correo (email.message) que es una imagen incrustada en el cuerpo (Content-ID o inline) y pequeña: logo
    o firma. Mismo criterio que Gmail (integrations.google_sync.imagen_valida). Se salta al bajar, sin IA."""
    from core import formatos
    if formatos.ext(nombre) not in formatos.IMG_EXT: return False
    inline = bool(parte.get("Content-ID")) or str(parte.get("Content-Disposition") or "").lower().startswith("inline")
    if not inline: return False
    from integrations.google_sync import imagen_valida
    dim = None
    try:
        import io
        from core.imagenes import abrir
        with abrir(io.BytesIO(datos)) as im: dim = im.size
    except Exception:  # noqa: BLE001
        pass
    return not imagen_valida(True, len(datos), *(dim or (None, None)))


def _pdf_texto(ruta) -> tuple[str, bool]:
    """(texto de las primeras páginas, ¿capa de texto fiable?). No es fiable si alguna página es una imagen casi entera
    con poco texto (escaneo con un sello o un pie de página en texto): eso lo decide la IA."""
    import pdfplumber
    partes, fiable = [], True
    with pdfplumber.open(ruta) as pdf:
        for p in pdf.pages[:PAGINAS]:
            t = p.extract_text() or ""
            partes.append(t)
            try:
                area = float(p.width) * float(p.height)
                img = sum(abs((float(i["x1"]) - float(i["x0"])) * (float(i["bottom"]) - float(i["top"]))) for i in p.images)
                if area and img > 0.5 * area and len(t.strip()) < MIN_TEXTO_ESCANEO: fiable = False
            except Exception:  # noqa: BLE001
                pass
            if hasattr(p, "close"): p.close()   # libera la caché de layout de pdfminer de esa página
    return "\n".join(partes), fiable


def texto_de(ruta) -> str | None:
    """Texto sin IA de las primeras páginas de un PDF (None si no es PDF ni hoja, o no se puede leer)."""
    from core import formatos
    ruta = Path(ruta)
    e = formatos.ext(ruta)
    try:
        if e == ".pdf":
            import pdfplumber
            with pdfplumber.open(ruta) as pdf:
                partes = []
                for p in pdf.pages[:PAGINAS]:
                    partes.append(p.extract_text() or "")
                    if hasattr(p, "close"): p.close()   # libera la caché de layout de pdfminer de esa página
            return "\n".join(partes)
        if e in formatos.TEXTO_EXT: return formatos.a_texto(ruta)
    except Exception:  # noqa: BLE001  (fichero raro: que lo intente la IA)
        return None
    return None


def revisar(ruta, nif: str) -> tuple[str, str] | None:
    """Antes de la IA: (código, motivo) para descartar sin gastar IA, o None para seguir. PDF de más de 10 páginas, o con
    texto que no parece una factura o no lleva el NIF del titular."""
    ruta = Path(ruta)
    paginas = None
    if ruta.suffix.lower() == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(ruta) as pdf:
                paginas = len(pdf.pages)
                if paginas > MAX_PAGINAS: return "mas_de_10_paginas", MOTIVOS["mas_de_10_paginas"]
        except Exception:  # noqa: BLE001
            return None
    from core import formatos
    e = formatos.ext(ruta)
    if e == ".pdf":
        try: texto, fiable = _pdf_texto(ruta)
        except Exception:  # noqa: BLE001  (PDF raro: que lo intente la IA)
            return None
        if not fiable: return None   # escaneo con algo de texto: no se juzga sin IA
        return decidir(texto, nif, paginas=paginas)
    texto = texto_de(ruta) or ""
    hoja = e in formatos.HOJA_EXT
    if hoja and len(texto.strip()) < MIN_TEXTO: return "no_parece_factura", MOTIVOS["no_parece_factura"]   # hoja vacía: no hay escaneo posible
    return decidir(texto, nif, hoja=hoja, paginas=paginas)
