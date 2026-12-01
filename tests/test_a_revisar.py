"""Editar una factura ya confirmada y pasarla otra vez a «por revisar» (POST /invoices/{id}/review): sigue siendo ingreso o
gasto, deja de contar como confirmada hasta que se confirme y queda en el historial. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_api import Base, PW


class ARevisar(Base):
    def setUp(self):
        super().setUp()
        u = self.alta(); self.cid = u["cliente_id"]
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.id = self.factura(self.cid, revisada=1)

    def test_confirmada_vuelve_a_revisar_y_se_confirma_otra_vez(self):
        self.assertEqual(self.c.get(f"/v1/invoices/{self.id}").json()["status"], "confirmada")
        r = self.c.post(f"/v1/invoices/{self.id}/review"); self.assertEqual(r.status_code, 200, r.text)
        j = r.json(); self.assertEqual((j["status"], j["kind"]), ("por_revisar", "gasto")); self.assertIn("revisión", j.get("reason", ""))
        self.assertIn(str(self.id), [x["id"] for x in self.c.get("/v1/invoices?status=por_revisar").json()["items"]])
        self.assertEqual(self.c.post(f"/v1/invoices/{self.id}/confirm", json={}).json()["status"], "confirmada")
        self.assertTrue(self.sql("SELECT count(*) FROM facturas_cambios WHERE accion='a revisar'")[0][0])

    def test_editar_una_confirmada(self):
        r = self.c.patch(f"/v1/invoices/{self.id}", json={"issuer": "Viveros Nuevos SL", "issuerNif": "B12345674", "date": "2026-09-01",
                                                          "base": 200, "vat": 42, "irpf": 0, "total": 242})
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json(); self.assertEqual((j["issuer"], j["total"], j["date"], j["status"]), ("Viveros Nuevos SL", 242, "2026-09-01", "confirmada"))

    def test_no_se_puede_con_otra_cuenta(self):
        from starlette.testclient import TestClient
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", "87654321X", cliente=otro)
        otro.post("/v1/auth/login", json={"email": "bea@gmail.com", "password": PW})
        self.assertEqual(otro.post(f"/v1/invoices/{self.id}/review").status_code, 404)


if __name__ == "__main__":
    unittest.main()
