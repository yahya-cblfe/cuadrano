"""Número de factura mal leído en un escaneo (F como P, O como 0). Se compara con la serie del mismo
proveedor, sin otra llamada a la IA. Textos y números sintéticos."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
import os, sqlite3, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.motor import corregir_numero_ocr
from core import pipeline as P
from core.db import init_db

FILA = ("INSERT INTO facturas (hash,cliente_id,archivo,origen,tipo,fecha,emisor_nif,receptor_nif,base,iva,total,cuadra,revisada,numero) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,1,0,?)")


class TestSerie(unittest.TestCase):
    def test_f_leida_como_p(self):
        previos = ["F2026001", "F2026002", "F2026003"]
        self.assertEqual(corregir_numero_ocr("P2026004", previos), "F2026004")
        self.assertEqual(corregir_numero_ocr("F2026005", previos), "F2026005")

    def test_o_leida_como_cero(self):
        previos = ["FO-100", "FO-101", "FO-102"]
        self.assertEqual(corregir_numero_ocr("F0-103", previos), "FO-103")
        self.assertEqual(corregir_numero_ocr("F2O26-003", ["F2026-001", "F2026-002"]), "F2026-003")

    def test_fv_con_separadores(self):
        self.assertEqual(corregir_numero_ocr("PV-26/005", ["FV-26/001", "FV-26/002"]), "FV-26/005")

    def test_no_toca_el_contador_ni_otra_serie(self):
        previos = ["F-100", "F-101", "F-102"]
        self.assertEqual(corregir_numero_ocr("F-1O3", previos), "F-1O3")          # la O está en el contador
        self.assertEqual(corregir_numero_ocr("P-9", previos), "P-9")              # el contador no tiene el mismo ancho
        self.assertEqual(corregir_numero_ocr("R-103", previos), "R-103")          # R no es una confusión de F
        self.assertEqual(corregir_numero_ocr("B-103", previos), "B-103")          # 8/B no se toca
        self.assertEqual(corregir_numero_ocr("P2026004", ["F2026001"]), "P2026004")  # una sola factura no basta
        self.assertEqual(corregir_numero_ocr("P-101", ["F-100", "F-101", "P-80", "P-81"]), "P-101")  # las dos series conviven

    def test_vacio(self):
        self.assertEqual(corregir_numero_ocr("", ["F1", "F2"]), "")
        self.assertEqual(corregir_numero_ocr("F2026004", []), "F2026004")


class TestEnLaCuenta(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:"); init_db(self.c)

    def _alta(self, h, nif, numero, cid=1):
        self.c.execute(FILA, (h, cid, h + ".pdf", "drive", "gasto", "2026-03-01", nif, "12345678Z", 100, 21, 121, numero))

    def test_corrige_y_no_mezcla_proveedores(self):
        self._alta("a", "B12345674", "F2026001")
        self._alta("b", "B-12.345.674", "F2026002")   # el mismo NIF, escrito de otra forma
        self._alta("c", "A11111119", "P2026009")       # otro proveedor, con su propia serie
        d = {"emisor_nif": "ESB12345674", "numero": "P2026008"}
        self.assertEqual(P._numero_con_serie(self.c, 1, d, "P2026008"), "F2026008")
        self.assertEqual(d["numero"], "F2026008")
        self.assertIn("serie del proveedor", d["motivo"])
        otro = {"emisor_nif": "A11111119", "numero": "P2026010"}
        self.assertEqual(P._numero_con_serie(self.c, 1, otro, "P2026010"), "P2026010")
        self.assertNotIn("motivo", otro)

    def test_otra_cuenta_no_cuenta(self):
        self._alta("a", "B12345674", "F2026001", cid=2)
        self._alta("b", "B12345674", "F2026002", cid=2)
        d = {"emisor_nif": "B12345674"}
        self.assertEqual(P._numero_con_serie(self.c, 1, d, "P2026003"), "P2026003")


if __name__ == "__main__":
    unittest.main()
