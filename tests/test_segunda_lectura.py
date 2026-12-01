"""Segunda lectura (imagen + texto) de lo que sale por debajo de 0,85: si coincide sube la confianza y trae el nombre que
faltaba; si no, se queda por revisar diciendo en qué difiere; con un problema de verdad (tu NIF no sale) no sube nunca."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.pipeline as P
from core.motor import confianza

YO = "08960243H"
D = {"numero": "31", "emisor_nombre": "Jordi", "emisor_nif": YO, "receptor_nombre": "N/A", "receptor_nif": "H33835828",
     "fecha": "2026-03-30", "base": 183.96, "iva": 38.63, "total": 222.59, "irpf": 0.0}
LEIDA = {**D, "receptor_nombre": "Electrotec 16 A"}


class Segunda(unittest.TestCase):
    def correr(self, d, d2):
        conf = confianza(d, True, "ingreso")
        with mock.patch("core.motor.segunda_lectura", return_value=d2) as s:
            return conf, P._segunda("f.pdf", "texto", YO, d, "ingreso", True, conf), s

    def test_coincide_sube_y_trae_el_nombre(self):
        d = dict(D); antes, despues, _ = self.correr(d, dict(LEIDA))
        self.assertLess(antes, P.CONF_MIN); self.assertGreaterEqual(despues, P.CONF_MIN)
        self.assertEqual(d["receptor_nombre"], "Electrotec 16 A")

    def test_no_coincide_sigue_por_revisar(self):
        d = dict(D); _, despues, _ = self.correr(d, {**LEIDA, "total": 300, "emisor_nif": "H33835828", "receptor_nif": YO})
        self.assertLessEqual(despues, 0.5); self.assertIn("total", d["motivo"]); self.assertIn("ingreso/gasto", d["motivo"])

    def test_problema_de_verdad_no_sube(self):
        d = {**D, "sin_mi_nif": True, "emisor_nif": ""}; _, despues, _ = self.correr(d, dict(LEIDA, emisor_nif=""))
        self.assertLess(despues, P.CONF_MIN)

    def test_sin_segunda_lectura_se_queda_igual(self):
        d = dict(D); antes, despues, _ = self.correr(d, None); self.assertEqual(antes, despues)


if __name__ == "__main__":
    unittest.main()
