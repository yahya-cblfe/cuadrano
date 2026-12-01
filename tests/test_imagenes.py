"""core/imagenes.abrir: solo formatos aceptados (por contenido) y tope de píxeles; Pillow >= 13 (CVE de 12.3.0)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import io, os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import PIL
from PIL import Image
from core import imagenes


class Abrir(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def _img(self, nombre, fmt, size=(40, 30), mode="RGB"):
        p = self.d / nombre; Image.new(mode, size).save(p, fmt); return p

    def test_pillow_without_known_cves(self):
        self.assertGreaterEqual(int(PIL.__version__.split(".")[0]), 13)

    def test_accepted_formats_open(self):
        for n, f in (("a.jpg", "JPEG"), ("a.png", "PNG"), ("a.tif", "TIFF"), ("a.webp", "WEBP"), ("a.gif", "GIF")):
            with imagenes.abrir(self._img(n, f)) as im: self.assertEqual(im.size, (40, 30))

    def test_other_formats_disguised_as_jpg_are_refused(self):
        for fmt in ("BMP", "XBM", "PCX", "ICO"):
            mode = "1" if fmt == "XBM" else "RGB"
            buf = io.BytesIO(); Image.new(mode, (16, 16)).save(buf, fmt)
            p = self.d / f"factura_{fmt}.jpg"; p.write_bytes(buf.getvalue())
            with self.assertRaises(PIL.UnidentifiedImageError, msg=fmt): imagenes.abrir(p)

    def test_pixel_bomb_is_refused(self):
        p = self._img("bomba.png", "PNG", size=(10_000, 6_000), mode="1")   # 60 Mpx, pocos KB en disco
        with self.assertRaises(Image.DecompressionBombError): imagenes.abrir(p)

    def test_reducir_uses_whitelist(self):
        from core import llm
        p = self.d / "x.jpg"; buf = io.BytesIO(); Image.new("RGB", (8, 8)).save(buf, "BMP"); p.write_bytes(buf.getvalue())
        with self.assertRaises(PIL.UnidentifiedImageError): llm.reducir(p)


if __name__ == "__main__":
    unittest.main()
