"""Aceptar en Revisión una factura que el escaneo dejó «por revisar» (tipo 'revisar'): la app enseña ingreso o gasto según
los NIF y aceptar sin tocarlo usa ese mismo tipo, en vez de responder «Indica si es un ingreso o un gasto». BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_api import Base, PW
from core.db import connect


class AceptarRevision(Base):
    def setUp(self):
        super().setUp()
        self.cid = self.alta()["cliente_id"]   # NIF del titular: 12345678Z
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})

    def tipo(self, rid):
        c = connect(self.path)
        try: return c.execute("SELECT tipo FROM facturas WHERE rowid=?", (rid,)).fetchone()[0]
        finally: c.close()

    def test_titular_emisor_es_ingreso(self):
        rid = self.factura(self.cid, tipo="revisar", emisor_nif="12345678Z", receptor_nif="B12345678", confianza=0.6)
        self.assertEqual(self.c.get(f"/v1/invoices/{rid}").json()["kind"], "ingreso")
        r = self.c.post(f"/v1/invoices/{rid}/confirm")
        self.assertEqual(r.status_code, 200, r.text); self.assertEqual(self.tipo(rid), "ingreso")

    def test_titular_receptor_es_gasto(self):
        rid = self.factura(self.cid, tipo="revisar", confianza=0.6)   # receptor = titular
        self.assertEqual(self.c.get(f"/v1/invoices/{rid}").json()["kind"], "gasto")
        self.assertEqual(self.c.post(f"/v1/invoices/{rid}/confirm").status_code, 200); self.assertEqual(self.tipo(rid), "gasto")

    def test_sin_nif_del_titular_hay_que_elegir(self):
        rid = self.factura(self.cid, tipo="revisar", emisor_nif="B11111111", receptor_nif="B22222222", confianza=0.6)
        self.assertEqual(self.c.post(f"/v1/invoices/{rid}/confirm").json()["error"]["code"], "kind_required")
        self.assertEqual(self.c.post(f"/v1/invoices/{rid}/confirm", json={"kind": "gasto"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
