"""Texto para buscar: el carácter nulo (algunos PDF lo traen) se quita antes de guardar (Postgres lo rechaza con DataError),
y un documento que falla no deja sin texto a los demás de la cuenta (pasaba cada hora con la factura de Anthropic)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import textos
from core.db import connect, init_db


class TextosNulos(unittest.TestCase):
    def setUp(self):
        self.c = init_db(connect(os.path.join(tempfile.mkdtemp(), "t.db"))); self.addCleanup(self.c.close)
        self.c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana', '12345678Z')")
        for i in (1, 2):
            self.c.execute("INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, total, cuadra, revisada, confianza) VALUES (?,1,?,'drive','gasto',1,1,1,1)",
                           (f"h{i}", f"f{i}.pdf"))
        self.c.commit()

    def test_sin_nulos(self):
        textos.guardar(self.c, 1, 1, "Invoice\x009BF\x00 Total", "pdf", "Anthropic\x00"); self.c.commit()
        o = self.c.execute("SELECT original, texto FROM factura_textos WHERE factura_rowid=1").fetchone()
        self.assertNotIn("\x00", o[0] + o[1]); self.assertIn("Invoice9BF", o[0])

    def test_uno_falla_y_los_demas_siguen(self):
        def leer(ruta):
            if "f2" in str(ruta): raise ValueError("PDF roto")
            return "FACTURA 1 TOTAL 10,00", "pdf"
        with mock.patch("core.storage.existe", return_value=True), mock.patch("core.storage.ruta_local", side_effect=lambda k: k), \
             mock.patch("core.storage.soltar"), mock.patch.object(textos, "de_fichero", side_effect=leer):
            r = textos.rellenar(self.c, 1, max_ia=0)
        self.assertEqual((r["texto"], r.get("errores")), (1, 1))
        self.assertEqual(self.c.execute("SELECT count(*) FROM factura_textos").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
