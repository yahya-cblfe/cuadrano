"""La salida de test_app_edit no revienta en cp1252. No abre la app ni facturas.db."""
import io, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from consola import out, segura


class Cp1252(unittest.TestCase):
    def test_el_signo_menos_largo_no_revienta(self):
        bruto = io.BytesIO()
        estricto = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
        with self.assertRaises(UnicodeEncodeError):
            estricto.write("Base + IVA \u2212 IRPF \u00b7 \u00faltimo\n"); estricto.flush()
        texto = io.TextIOWrapper(bruto, encoding="cp1252", errors="strict")
        anterior = sys.stdout
        sys.stdout = texto
        try:
            out("aviso:", "Base + IVA \u2212 IRPF \u00b7 \u00faltimo")
            texto.flush()
        finally:
            sys.stdout = anterior
        self.assertIn("IRPF", bruto.getvalue().decode("cp1252"))
        self.assertNotIn(b"\x00", bruto.getvalue())

    def test_reconfigure_deja_replace(self):
        bruto = io.BytesIO()
        texto = io.TextIOWrapper(bruto, encoding="cp1252", errors="strict")
        anterior = sys.stdout
        sys.stdout = texto
        try:
            segura()
            self.assertEqual(texto.errors, "replace")
            texto.write("\u2212\n"); texto.flush()
        finally:
            sys.stdout = anterior
        self.assertTrue(bruto.getvalue())

    def test_si_no_se_puede_reconfigurar_escribe_en_el_buffer(self):
        bruto = io.BytesIO()

        class Duro(io.TextIOWrapper):
            def reconfigure(self, **k):
                raise OSError("consola fija")
            def write(self, s):
                raise UnicodeEncodeError("cp1252", s, 0, 1, "strict")

        texto = Duro(bruto, encoding="cp1252", errors="strict")
        anterior = sys.stdout
        sys.stdout = texto
        try: out("\u2212")
        finally: sys.stdout = anterior
        self.assertTrue(bruto.getvalue())



if __name__ == "__main__":
    unittest.main()
