"""Recargo de equivalencia: 5,2 % / 1,4 % / 0,5 % sobre la base al 21 / 10 / 4 entra en el total.
Sin esto la factura se iba a revisar, o se aprobaba con el total = base + IVA (el recargo quitado).
Textos sintéticos, al estilo de tools/gen_realistas.py. El 5,2 no es un tipo de IVA."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import sys as _sys
from pathlib import Path as _P
_sys.path.insert(0, str(_P(__file__).resolve().parents[1]))
import unittest

from core import llm
from core.motor import (
    PROMPT, PROMPT_VERIFICA, RECARGO_EQ, TIPOS_IVA, aplicar_impresos, checks, cuadra_ok,
    recargo_de_desglose, totales_impresos,
)


def _factura(cuerpo: str) -> str:
    return "FACTURA F-100\n" + cuerpo + "\nOperación sujeta a recargo de equivalencia."


class TestCuadra(unittest.TestCase):
    def test_tipos(self):
        self.assertTrue(cuadra_ok(100, 21, 126.20))                 # 5,2 %
        self.assertTrue(cuadra_ok(100, 10, 111.40))                 # 1,4 %
        self.assertTrue(cuadra_ok(200, 8, 209.00))                  # 0,5 %
        self.assertTrue(cuadra_ok(100, 21, 111.20, 15))             # con IRPF 15
        self.assertTrue(cuadra_ok(-100, -21, -126.20))              # rectificativa
        self.assertTrue(cuadra_ok(-100, -21, -111.20, -15))
        self.assertTrue(cuadra_ok(150, 26, 181.90, recargo=5.90))   # 21 % de 100 + 10 % de 50
        self.assertFalse(cuadra_ok(150, 26, 181.90))                # sin el importe, no se puede adivinar el reparto
        self.assertFalse(cuadra_ok(100, 21, 130))
        self.assertFalse(cuadra_ok(600, 126, 700, 0))
        self.assertTrue(cuadra_ok(600, 126, 726, 90))               # sigue cuadrando sin recargo, antes que con él
        self.assertFalse(cuadra_ok(600, 126, 636.05, 90))
        self.assertFalse(cuadra_ok(0, 0, 0))

    def test_no_es_tipo_de_iva(self):
        self.assertNotIn(5.2, TIPOS_IVA)
        self.assertEqual(RECARGO_EQ, {21: 5.2, 10: 1.4, 4: 0.5})
        self.assertEqual(recargo_de_desglose([(21, 100, 21), (10, 50, 5)]), 5.90)

    def test_el_prompt_lo_pide(self):
        self.assertIn("recargo", PROMPT)
        self.assertIn("5,2", PROMPT)
        self.assertIn("recargo", PROMPT_VERIFICA)
        self.assertIn("recargo", llm.FACTURA_SCHEMA["properties"])
        self.assertIn("recargo", llm.VERIFICA_SCHEMA["properties"])


class TestImpresos(unittest.TestCase):
    def test_linea_como_gen_realistas(self):
        t = _factura("Base imponible 21 % 100,00\nIVA 21 % 21,00\nRecargo de equivalencia 5,2 % 5,20\nTOTAL 126,20 €")
        r = totales_impresos(t)
        self.assertEqual((r["base"], r["iva"], r["recargo"], r["total"]), (100.0, 21.0, 5.20, 126.20))
        self.assertNotIn("recargo", totales_impresos("Recargo Consorcio: 3,50 €\nBase imponible: 100,00\nIVA 21%: 21,00\nTOTAL: 121,00"))

    def test_el_modelo_se_dejo_el_recargo(self):
        # el modelo guardó base + IVA; el total impreso sí lo incluye
        t = _factura("Base imponible 21 % 100,00\nIVA 21 % 21,00\nRecargo de equivalencia 5,2 % 5,20\nTOTAL 126,20 €")
        d = aplicar_impresos({"base": 100.0, "iva": 21.0, "total": 121.0, "irpf": 0}, t)
        self.assertEqual((d["total"], d["recargo"]), (126.20, 5.20))
        self.assertTrue(cuadra_ok(d["base"], d["iva"], d["total"], d["irpf"], recargo=d["recargo"]))
        self.assertIn("total", d["motivo_importes"])

    def test_sin_la_palabra_pero_el_total_lo_incluye(self):
        t = "Base imponible 21 % 100,00\nIVA 21 % 21,00\nTOTAL 126,20 €"
        d = aplicar_impresos({"base": 100.0, "iva": 21.0, "total": 121.0, "irpf": 0}, t)
        self.assertEqual((d["base"], d["iva"], d["total"], d["recargo"]), (100.0, 21.0, 126.20, 5.20))

    def test_diez_y_cuatro(self):
        d10 = aplicar_impresos({"base": 100, "iva": 10, "total": 110, "irpf": 0},
                               _factura("Base imponible 10 % 100,00\nIVA 10 % 10,00\nRecargo de equivalencia 1,4 % 1,40\nTOTAL 111,40 €"))
        d4 = aplicar_impresos({"base": 200, "iva": 8, "total": 208, "irpf": 0},
                              _factura("Base imponible 4 % 200,00\nIVA 4 % 8,00\nRecargo de equivalencia 0,5 % 1,00\nTOTAL 209,00 €"))
        self.assertEqual((d10["total"], d10["recargo"]), (111.40, 1.40))
        self.assertEqual((d4["total"], d4["recargo"]), (209.00, 1.00))

    def test_varios_tipos(self):
        t = _factura("Base imponible 21 % 100,00\nIVA 21 % 21,00\nBase imponible 10 % 50,00\nIVA 10 % 5,00\n"
                     "Recargo de equivalencia 5,2 % 5,20\nRecargo de equivalencia 1,4 % 0,70\nTOTAL 181,90 €")
        r = totales_impresos(t)
        self.assertEqual((r["base"], r["iva"], r["recargo"], r["total"]), (150.0, 26.0, 5.90, 181.90))
        d = aplicar_impresos({"base": 150.0, "iva": 26.0, "total": 176.0, "irpf": 0}, t)
        self.assertEqual((d["total"], d["recargo"]), (181.90, 5.90))
        self.assertTrue(cuadra_ok(d["base"], d["iva"], d["total"], recargo=d["recargo"]))
        self.assertEqual(sorted((x["tipo"], x["base"]) for x in d["iva_desglose"]), [(10, 50.0), (21, 100.0)])

    def test_con_irpf_y_rectificativa(self):
        t = _factura("Base imponible: 100,00 €\nIVA 21%: 21,00 €\nRecargo de equivalencia 5,2 % 5,20\n"
                     "Retención IRPF 15%: -15,00 €\nTOTAL: 111,20 €")
        d = aplicar_impresos({"base": 100.0, "iva": 21.0, "irpf": 15, "total": 106.0}, t)
        self.assertEqual((d["irpf"], d["total"], d["recargo"]), (15.0, 111.20, 5.20))
        self.assertTrue(checks(d)["cuadra"])
        neg = "Base imponible: -100,00 €\nIVA 21%: -21,00 €\nRecargo de equivalencia 5,2 % -5,20\nTOTAL: -126,20 €"
        d = aplicar_impresos({"base": -100.0, "iva": -21.0, "irpf": 0, "total": -121.0}, neg)
        self.assertEqual((d["total"], d["recargo"]), (-126.20, -5.20))
        self.assertTrue(cuadra_ok(d["base"], d["iva"], d["total"], recargo=d["recargo"]))

    def test_sin_linea_de_iva(self):
        # solo base y total: el hueco es 26,2 %, no un tipo de IVA; no se tira el total
        d = aplicar_impresos({"base": 100.0, "iva": 0.0, "total": 100.0, "irpf": 0},
                             "Base imponible: 100,00 €\nTOTAL: 126,20 €")
        self.assertEqual((d["iva"], d["total"], d.get("recargo")), (21.0, 126.20, 5.20))

    def test_una_normal_no_gana_recargo(self):
        d = aplicar_impresos({"base": 100.0, "iva": 21.0, "total": 121.0, "irpf": 0},
                             "Base imponible 21 % 100,00\nIVA 21 % 21,00\nTOTAL 121,00 €")
        self.assertEqual(d["total"], 121.0)
        self.assertFalse(d.get("recargo"))
        self.assertNotIn("recargo", totales_impresos("Operación sujeta a recargo de equivalencia.\nTOTAL: 10,00 €"))


if __name__ == "__main__":
    unittest.main()
