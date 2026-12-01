"""Aprender de las correcciones (core.reglas): por cuenta, por NIF o nombre de la otra parte; se aplican en la próxima
factura sin tocar tu NIF si no sale en el documento; GET/DELETE /rules. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from starlette.testclient import TestClient
from tests.test_api import Base, PW
from core import reglas
from core.db import connect


class Reglas(Base):
    def setUp(self):
        super().setUp()
        self.cid = self.alta()["cliente_id"]
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.id = self.factura(self.cid, revisada=1, emisor_nif="B12345674", emisor_nombre="N/A")

    def test_corregir_aprende_y_se_aplica(self):
        r = self.c.patch(f"/v1/invoices/{self.id}", json={"issuer": "Viveros Nuevos SL"}); self.assertEqual(r.status_code, 200, r.text)
        items = self.c.get("/v1/rules").json()["items"]
        self.assertEqual([(x["nif"], x["name"], x["kind"]) for x in items], [("B12345674", "Viveros Nuevos SL", "gasto")])
        c = connect(self.path)
        try:   # próxima factura de esa empresa, leída al revés por la IA y sin nombre
            d = {"emisor_nif": "12345678Z", "emisor_nombre": "Ana", "receptor_nif": "B12345674", "receptor_nombre": ""}
            self.assertEqual(reglas.aplicar(c, self.cid, d, "ingreso", "12345678Z", "Ana"), "gasto")
            self.assertEqual((d["emisor_nif"], d["emisor_nombre"], d["receptor_nif"], d["por_regla"]), ("B12345674", "Viveros Nuevos SL", "12345678Z", 1))
            d2 = {"emisor_nif": "B12345674", "receptor_nif": "", "sin_mi_nif": True}   # tu NIF no sale: la regla no lo inventa
            reglas.aplicar(c, self.cid, d2, "gasto", "12345678Z"); self.assertEqual(d2["receptor_nif"], "")
        finally: c.close()

    def test_sin_aprender_y_otra_cuenta(self):
        self.c.patch(f"/v1/invoices/{self.id}", json={"issuer": "Viveros Nuevos SL", "learn": False})
        self.assertEqual(self.c.get("/v1/rules").json()["items"], [])
        self.c.patch(f"/v1/invoices/{self.id}", json={"issuer": "Viveros Nuevos SL"})
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com"); self.alta("bea@gmail.com", "87654321X", cliente=otro)
        otro.post("/v1/auth/login", json={"email": "bea@gmail.com", "password": PW})
        self.assertEqual(otro.get("/v1/rules").json()["items"], [])
        rid = self.c.get("/v1/rules").json()["items"][0]["id"]
        self.assertEqual(otro.delete(f"/v1/rules/{rid}").status_code, 404)
        self.assertEqual(self.c.delete(f"/v1/rules/{rid}").status_code, 200); self.assertEqual(self.c.get("/v1/rules").json()["items"], [])

    def test_mover_a_no_detectadas_aprende(self):
        self.assertEqual(self.c.post(f"/v1/invoices/{self.id}/move-to-undetected").status_code, 200)
        c = connect(self.path)
        try: self.assertEqual(reglas.no_detectada_por_texto(c, self.cid, {"B12345674"})["tipo"], "no_detectada")
        finally: c.close()

    def test_historial_de_confirmadas(self):
        """Sin regla: si todas tus confirmadas con ese NIF son gasto, la próxima (leída al revés) también; con dudas, nada."""
        self.factura(self.cid, revisada=1, emisor_nif="B89931653", emisor_nombre="Riegos Ruiz SL")
        c = connect(self.path)
        try:
            d = {"emisor_nif": "12345678Z", "receptor_nif": "B89931653", "receptor_nombre": "N/A"}
            self.assertEqual(reglas.por_historial(c, self.cid, d, "ingreso", "12345678Z", "Ana"), "gasto")
            self.assertEqual((d["emisor_nif"], d["emisor_nombre"], d["por_regla"]), ("B89931653", "Riegos Ruiz SL", 2))
        finally: c.close()
        self.factura(self.cid, revisada=1, tipo="ingreso", emisor_nif="12345678Z", receptor_nif="B89931653")
        c = connect(self.path)
        try:
            d = {"emisor_nif": "12345678Z", "receptor_nif": "B89931653"}
            self.assertEqual(reglas.por_historial(c, self.cid, d, "ingreso", "12345678Z"), "ingreso"); self.assertNotIn("por_regla", d)
        finally: c.close()

    def test_clave(self):
        self.assertEqual(reglas.clave("B-12345674", "x"), "N:B12345674")
        self.assertEqual(reglas.clave(None, "Super Montserrat, S.L.U."), "M:SUPER MONTSERRAT")
        self.assertIsNone(reglas.clave(None, "N/A"))


if __name__ == "__main__":
    unittest.main()
