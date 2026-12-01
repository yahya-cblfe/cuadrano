"""Copias temporales de facturas (imagen reducida para la IA, páginas de TIFF/PDF escaneado): nombre único y borradas
nada más usarlas (en Cloud Run /tmp es memoria y son datos de clientes)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
from core import formatos, llm, motor


class Temporales(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = mock.patch.object(tempfile, "tempdir", str(self.tmp)); self.p.start()
        self.src = Path(tempfile.mkdtemp(dir=self.tmp)) / "factura.jpg"; Image.new("RGB", (50, 40)).save(self.src)

    def tearDown(self):
        self.p.stop()

    def restos(self):
        return [p.name for p in self.tmp.iterdir() if p.is_file()]

    def test_reducir_is_unique(self):
        a, b = llm.reducir(self.src), llm.reducir(self.src)
        self.assertNotEqual(a, b)
        for x in (a, b): os.unlink(x)

    def test_local_llm_deletes_its_copy(self):
        visto = []
        def chat(m, msg, opts): visto.append(Path(msg["images"][0]).exists()); return {"message": {"content": "{}"}}
        with mock.patch.object(llm, "_chat_local", chat), mock.patch.dict(sys.modules, {"ollama": mock.Mock(ResponseError=Exception)}):
            llm._local("x", self.src, None)
        self.assertEqual(visto, [True]); self.assertEqual(self.restos(), [])

    def test_tiff_pages_are_deleted_after_reading(self):
        t = self.tmp / "multi.tif"; Image.new("RGB", (30, 30)).save(t, save_all=True, append_images=[Image.new("RGB", (30, 30))])
        antes = set(self.restos())
        with mock.patch.object(motor, "_por_paginas", return_value={"numero": "1"}):
            motor.leer(t, "12345678Z")
        self.assertEqual(set(self.restos()), antes)


if __name__ == "__main__":
    unittest.main()
