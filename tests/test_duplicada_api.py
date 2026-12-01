"""Filas tipo='duplicada' (marcar_duplicados): la API las da como 'descartada' con reason 'duplicada' y no cuentan en
resumen, por revisar, ni uso. Solo BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base


class Duplicada(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        self.ok = self.factura(self.cid, archivo="a.pdf")
        self.antes_uso = self.c.get("/v1/usage").json()
        self.antes = self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()
        # copia que marcar_duplicados dejo como 'duplicada' (y que ademas no cuadra: no debe pedir revision)
        self.dup = self.factura(self.cid, archivo="b.pdf", tipo="duplicada", motivo="duplicada de a.pdf", cuadra=0)

    def test_estado_y_reason(self):
        f = self.c.get(f"/v1/invoices/{self.dup}").json()
        self.assertEqual((f["status"], f["reason"]), ("descartada", "duplicada"))
        self.assertEqual(self.c.get(f"/v1/invoices/{self.ok}").json()["status"], "confirmada")

    def test_no_sale_en_el_listado_normal_y_si_en_descartadas(self):
        ids = [x["id"] for x in self.c.get("/v1/invoices").json()["items"]]
        self.assertEqual(ids, [str(self.ok)])
        d = self.c.get("/v1/invoices", params={"status": "descartada"}).json()["items"]
        self.assertEqual([(x["id"], x["status"], x["reason"]) for x in d], [(str(self.dup), "descartada", "duplicada")])
        for st in ("confirmada", "por_revisar"):
            self.assertNotIn(str(self.dup), [x["id"] for x in self.c.get("/v1/invoices", params={"status": st}).json()["items"]])

    def test_no_cuenta_en_resumen_ni_por_revisar_ni_uso(self):
        s = self.c.get("/v1/summary", params={"year": 2026, "q": 3}).json()
        self.assertEqual(s, self.antes)
        self.assertEqual((s["expenses"], s["invoiceCount"], s["toReview"]), (100.0, 1, 0))
        self.assertEqual(self.c.get("/v1/usage").json(), self.antes_uso)


if __name__ == "__main__":
    unittest.main()
