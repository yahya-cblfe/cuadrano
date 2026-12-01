"""Lo que la IA no puede inventar (2026-10-23): tu NIF en una factura que no lo lleva (Anthropic restaurada salió con tu NIF
de receptor) y nombres que no son nombres («NOMBRE DEL CLIENTE (A COMPLETAR…)», «N/A»). Ninguna de las dos pasa sola."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.motor import confianza, limpiar_nombres, nombre_valido

BUENA = {"numero": "31", "emisor_nombre": "Jordi Del Riu", "emisor_nif": "08960243H", "receptor_nombre": "Electrotec 16 A",
         "receptor_nif": "B88713862", "fecha": "2026-09-01", "base": 100.0, "iva": 21.0, "total": 121.0, "irpf": 0.0}


class Nombres(unittest.TestCase):
    def test_huecos(self):
        for s in ("N/A", "NOMBRE DEL CLIENTE (A COMPLETAR CON LA INFORMACIÓN PROPORCIONADA)", "XXXX", "Nombre Cliente", "", "—", "None", "Cliente"):
            self.assertFalse(nombre_valido(s), s)
        for s in ("Electrotec 16 A", "SUPER MONTSERRAT, S.L.U", "Anthropic Ireland, Limited", "Ana", "BBVA", "Clientes Unidos SL"):
            self.assertTrue(nombre_valido(s), s)

    def test_limpiar(self):
        d = {**BUENA, "receptor_nombre": "NOMBRE DEL CLIENTE (A COMPLETAR)"}; limpiar_nombres(d)
        self.assertEqual(d["receptor_nombre"], ""); self.assertEqual(d["emisor_nombre"], "Jordi Del Riu")


class Confianza(unittest.TestCase):
    def test_buena_pasa(self):
        self.assertGreaterEqual(confianza(dict(BUENA), True, "ingreso"), 0.85)

    def test_sin_nombre_de_la_otra_parte_no_pasa(self):
        self.assertLess(confianza({**BUENA, "receptor_nombre": "N/A"}, True, "ingreso"), 0.85)
        self.assertLess(confianza({**BUENA, "emisor_nombre": ""}, True, "gasto"), 0.85)
        self.assertGreaterEqual(confianza({**BUENA, "emisor_nombre": ""}, True, "ingreso"), 0.85)   # el mío vacío no importa

    def test_sin_mi_nif_no_pasa(self):
        self.assertLessEqual(confianza({**BUENA, "sin_mi_nif": True}, True, "gasto"), 0.5)


if __name__ == "__main__":
    unittest.main()
