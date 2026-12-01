"""Llamada corta («¿es una factura?») antes de la lectura completa.

Solo descarta si responde «no» y el texto no trae señales fuertes (número de factura, base e IVA,
ticket). Un fallo o una duda siguen a la lectura de siempre. En las pruebas no se llama, salvo
CRIBA_BARATA=1. CRIBA_BARATA=0 la apaga del todo.
"""
import os
import tempfile
from pathlib import Path

PROMPT = (
    "¿Esto es una factura, un ticket o un recibo? Responde solo JSON con es = si, no o duda. "
    "Responde no únicamente si estás seguro de que NO lo es: catálogo, contrato, nómina, extracto, "
    "presupuesto, albarán, pedido, newsletter, logo o publicidad. "
    "Si ves una factura con número, base e IVA, un ticket, o no estás seguro, responde si o duda."
)
ESQUEMA = {"type": "OBJECT", "properties": {"es": {"type": "STRING", "enum": ["si", "no", "duda"]}}, "required": ["es"]}


def activa() -> bool:
    flag = os.getenv("CRIBA_BARATA")
    if flag == "0":
        return False
    if flag == "1":
        return True
    return os.getenv("FACTURAS_TESTING") != "1"


def descartar(ruta) -> bool:
    return juzgar(ruta) == "no"


def descartar_texto(texto: str) -> bool:
    return juzgar_texto(texto) == "no"


def juzgar_texto(texto: str) -> str:
    """Misma decisión, solo con el texto (sin abrir el fichero). 'si' si hay señales de factura, sin llamar."""
    if not activa():
        return "duda"
    from core import prefiltro
    if prefiltro.senales_factura(texto or ""):
        return "si"
    if not texto or len(texto.strip()) < 40:
        return "duda"
    try:
        from core import llm
        res = llm.extraer(texto[:1500], PROMPT, schema=ESQUEMA)
    except Exception:  # noqa: BLE001
        return "duda"
    return _leer_es(res, texto)


def _leer_es(res, texto: str) -> str:
    from core import prefiltro
    es = str((res or {}).get("es") or "").strip().lower()
    # Número de factura, base e IVA, ticket, o NIF junto a un total: un «no» no vale.
    if es == "no" and not prefiltro.senales_factura(texto):
        return "no"
    return es if es in ("si", "duda") else "duda"


def juzgar(ruta) -> str:
    """'si', 'no' o 'duda'. 'duda' no descarta."""
    if not activa():
        return "duda"
    from core import prefiltro
    ruta = Path(ruta)
    try:
        texto = prefiltro.texto_de(ruta) or ""
    except Exception:  # noqa: BLE001
        texto = ""
    if texto and len(texto.strip()) >= 40:
        return juzgar_texto(texto)
    if prefiltro.senales_factura(texto):
        return "si"
    entrada, imagen = _imagen(ruta)
    if entrada is None:
        return "duda"
    try:
        from core import llm
        res = llm.extraer(entrada, PROMPT, schema=ESQUEMA)
    except Exception:  # noqa: BLE001
        return "duda"
    finally:
        if imagen:
            Path(imagen).unlink(missing_ok=True)
    return _leer_es(res, texto)


def _imagen(ruta: Path):
    try:
        from PIL import Image
        from core import formatos
        e = formatos.ext(ruta)
        if e == ".pdf":
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(str(ruta))
            try:
                if len(pdf) < 1:
                    return None, None
                pg = pdf[0]
                w, h = pg.get_size()
                im = pg.render(scale=max(0.4, 512 / max(w, h, 1))).to_pil().convert("RGB")
            finally:
                pdf.close()
        elif e in formatos.IMG_CONV or str(ruta).lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")):
            from core.imagenes import abrir   # solo formatos admitidos y con tope de píxeles
            with abrir(ruta) as src: im = src.convert("RGB")
            im.thumbnail((512, 512))
        else:
            return None, None
        p = Path(tempfile.gettempdir()) / f"criba_{ruta.stem[:24]}_{os.urandom(3).hex()}.jpg"
        im.save(p, "JPEG", quality=70)
        return p, p
    except Exception:  # noqa: BLE001
        return None, None
