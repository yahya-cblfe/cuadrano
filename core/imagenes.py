"""Único punto para abrir imágenes que llegan de fuera (subidas, correo, Telegram, Gmail/Drive, IMAP).

Solo los formatos que aceptamos (por contenido, no por extensión): un fichero «factura.jpg» que en realidad es EPS, MSP,
XBM, ICNS... no llega a los decodificadores de Pillow con fallos conocidos. Y un tope de píxeles más bajo que el de Pillow
(≈179 Mpx para el error) para que una imagen-bomba no se coma la memoria de Cloud Run."""
from PIL import Image

try:
    import pillow_heif; pillow_heif.register_heif_opener()
except ImportError:
    pass

FORMATOS = ("JPEG", "MPO", "PNG", "WEBP", "GIF", "TIFF", "HEIF")   # MPO = JPEG de varias cámaras/iPhone
MAX_PIXELES = 50_000_000   # ~ 8000 x 6000; por encima: DecompressionBombError (la mitad: aviso)
Image.MAX_IMAGE_PIXELS = MAX_PIXELES // 2   # Pillow lanza el error al doble de este valor


def abrir(ruta):
    """Image.open limitado a FORMATOS. PIL.UnidentifiedImageError si es otra cosa; DecompressionBombError si es enorme."""
    Image.MAX_IMAGE_PIXELS = MAX_PIXELES // 2   # por si alguien lo cambió en el proceso
    Image.init()   # carga los plugins: sin esto formats= no los conoce
    return Image.open(ruta, formats=[f for f in FORMATOS if f in Image.OPEN])
