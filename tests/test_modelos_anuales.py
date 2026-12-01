"""Modelos 390 y 347 (plan Pro): cálculo a partir de las facturas y acceso por plan."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import os, sys, unittest
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from api.anuales import modelo_347, modelo_390
from test_api import Base as _ApiBase


def fila(tipo, q, base, iva, emisor="B11111111", receptor="12345678Z", irpf=0.0, anio=2026, **k):
    return {"tipo": tipo, "anio": anio, "trimestre": q, "base": base, "iva": iva, "irpf": irpf, "emisor_nif": emisor,
            "receptor_nif": receptor, "emisor_nombre": k.get("en", "Prov"), "receptor_nombre": k.get("rn", "Cli"),
            "cuadra": True, "revisada": False, "lowconf": False, "iva_desglose": None}


class Calculo(unittest.TestCase):
    def test_390_suma_los_303(self):
        t = pd.DataFrame([fila("ingreso", 1, 1000, 210, emisor="12345678Z", receptor="B2"), fila("ingreso", 3, 100, 10, emisor="12345678Z", receptor="B2"),
                          fila("gasto", 2, 200, 42), fila("ingreso", 1, 5000, 1050, anio=2025)])
        m = modelo_390(t, 2026)
        self.assertEqual(m["result"], 178.0)
        self.assertEqual([q["result"] for q in m["quarters"]], [210.0, -42.0, 10.0, 0.0])
        self.assertEqual(m["sum303"], m["result"])
        labels = {b["label"]: b["value"] for b in m["boxes"]}
        self.assertEqual(labels["IVA devengado: base imponible al 21 %"], 1000.0)
        self.assertEqual(labels["IVA devengado: cuota al 10 %"], 10.0)
        self.assertEqual(labels["Total cuotas de IVA devengado"], 220.0)
        self.assertEqual(labels["IVA deducible en operaciones interiores corrientes: cuota"], 42.0)

    def test_347_umbral_claves_y_exclusiones(self):
        yo = "12345678Z"
        t = pd.DataFrame([
            fila("ingreso", 1, 2000, 420, emisor=yo, receptor="B22222222", rn="Cliente SL"),   # 2420
            fila("ingreso", 3, 500, 105, emisor=yo, receptor="b-22222222"),                     # +605 = 3025 > umbral
            fila("ingreso", 2, 2400, 504, emisor=yo, receptor="B33333333"),                     # 2904: no llega
            fila("gasto", 4, 3000, 630, emisor="A44444444", en="Proveedor SA"),                 # 3630: compra, clave A
            fila("gasto", 2, 4000, 840, emisor="A55555555", irpf=600),                         # con retención: fuera
            fila("gasto", 2, 4000, 840, emisor=""),                                             # sin NIF: fuera
        ])
        m = modelo_347(t, 2026, yo)
        self.assertEqual([(p["nif"], p["key"], p["total"]) for p in m["parties"]], [("B22222222", "B", 3025.0), ("A44444444", "A", 3630.0)])
        self.assertEqual(m["parties"][0]["quarters"], [2420.0, 0.0, 605.0, 0.0])
        self.assertEqual(m["parties"][0]["name"], "Cliente SL")
        self.assertEqual((m["sales"], m["purchases"], m["excludedWithholding"], m["excludedNoNif"]), (3025.0, 3630.0, 1, 1))

    def test_347_exactamente_el_umbral_no_entra(self):
        t = pd.DataFrame([fila("gasto", 1, 2483.52, 521.54, emisor="A1")])   # 3005,06
        self.assertEqual(modelo_347(t, 2026, "X")["parties"], [])


class Acceso(_ApiBase):
    def test_gratis_403_y_pro_ok(self):
        u = self.alta(); cid = u["cliente_id"]
        self.factura(cid, tipo="ingreso", base=4000, iva=840, total=4840, receptor_nif="B22222222", fecha="2026-02-01")
        self.assertEqual(self.c.get("/v1/taxes/annual/390?year=2026").status_code, 200)   # prueba de 14 días: cuenta como Pro
        self.sql("UPDATE pruebas_pro SET inicio=0")
        for m in ("390", "347"):
            r = self.c.get(f"/v1/taxes/annual/{m}?year=2026")
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "plan_required"))
        self.sql("UPDATE usuarios SET plan='pro' WHERE id=?", (u["id"],))
        r = self.c.get("/v1/taxes/annual/347?year=2026")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([p["nif"] for p in r.json()["parties"]], ["B22222222"])
        csv = self.c.get("/v1/taxes/annual/347?year=2026&format=csv")
        self.assertIn("text/csv", csv.headers["content-type"]); self.assertIn("B22222222", csv.content.decode("utf-8-sig"))
        self.assertIn("Suma de los 303", self.c.get("/v1/taxes/annual/390?year=2026&format=csv").content.decode("utf-8-sig"))
        self.assertEqual(self.c.get("/v1/taxes/annual/390?year=abc").status_code, 400)

    def test_desconectar_reenvio(self):
        self.alta()
        self.assertEqual(self.c.request("DELETE", "/v1/sources/reenvio").status_code, 204)


if __name__ == "__main__":
    unittest.main()
