"""Cambiar NIF o nombre fiscal de una cuenta con NIF: solo con el código enviado al correo de la cuenta, una vez cada 30
días, y reclasificando las facturas con el NIF nuevo. Dirección y actividad, sin código; el primer NIF (alta), sin código."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, re, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base as _ApiBase

NUEVO = "87654321X"


class Fiscal(_ApiBase):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        self.enviados = []
        self.mail = mock.patch("core.mailer.enviar", side_effect=lambda para, asunto, texto: self.enviados.append((para, texto)) or True)
        self.mail.start()

    def tearDown(self):
        self.mail.stop(); super().tearDown()

    def codigo(self, **b) -> str:
        r = self.c.post("/v1/me/fiscal/code", json=b)
        self.assertEqual(r.status_code, 200, r.text)
        return re.search(r"\b(\d{6})\b", self.enviados[-1][1]).group(1)

    def test_sin_codigo_no_se_cambia_nif_ni_nombre(self):
        r = self.c.patch("/v1/me/fiscal", json={"nif": NUEVO})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "code_required"))
        r = self.c.patch("/v1/me/fiscal", json={"nombre": "Otro nombre"})
        self.assertEqual(r.json()["error"]["code"], "code_required")
        r = self.c.patch("/v1/me", json={"nif": NUEVO})   # tampoco por PATCH /me
        self.assertEqual(r.json()["error"]["code"], "code_required")
        self.assertEqual(self.c.patch("/v1/me/fiscal", json={"direccion": "C/ Mayor 1", "actividad": "jardinería"}).status_code, 200)
        self.assertEqual(self.c.get("/v1/me").json()["nif"], "12345678Z")

    def test_con_codigo_cambia_reclasifica_y_bloquea_30_dias(self):
        self.factura(self.cid, tipo="gasto", emisor_nif=NUEVO, receptor_nif="B12345674")      # la emití yo con el NIF nuevo -> ingreso
        self.factura(self.cid, tipo="ingreso", emisor_nif="12345678Z", receptor_nif=NUEVO)    # me la hicieron al NIF nuevo -> gasto
        self.factura(self.cid, tipo="gasto", emisor_nif="B12345674", receptor_nif="12345678Z")   # ni uno ni otro -> por revisar
        r = self.c.post("/v1/me/fiscal/code", json={"nif": NUEVO})
        self.assertEqual(r.json()["affects"], 3); self.assertIn("•", r.json()["to"])
        code = re.search(r"\b(\d{6})\b", self.enviados[-1][1]).group(1)
        self.assertEqual(self.enviados[-1][0], self.u["email"])                       # al correo de la cuenta
        self.assertEqual(self.c.patch("/v1/me/fiscal", json={"nif": NUEVO, "code": "000000" if code != "000000" else "111111"}).json()["error"]["code"], "code_invalid")
        self.assertEqual(self.c.patch("/v1/me/fiscal", json={"nif": "Y1234567X", "code": code}).status_code, 400)   # otro cambio
        r = self.c.patch("/v1/me/fiscal", json={"nif": NUEVO, "code": code})
        self.assertEqual(r.status_code, 200, r.text); self.assertEqual(r.json()["reclassified"], 3)
        self.assertEqual(sorted(t for (t,) in self.sql("SELECT tipo FROM facturas")), ["gasto", "ingreso", "revisar"])
        me = self.c.get("/v1/me").json()
        self.assertEqual(me["nif"], NUEVO); self.assertTrue(me["fiscalLockedUntil"])
        r = self.c.post("/v1/me/fiscal/code", json={"nombre": "Otro nombre"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "fiscal_too_soon"))
        self.assertEqual(self.c.patch("/v1/me/fiscal", json={"nif": NUEVO, "code": code}).status_code, 200)   # mismo NIF: no es cambio

    def test_codigo_caduca_por_intentos(self):
        code = self.codigo(nombre="Ana Jardines SL")
        malo = "000000" if code != "000000" else "111111"
        for _ in range(5): self.c.patch("/v1/me/fiscal", json={"nombre": "Ana Jardines SL", "code": malo})
        r = self.c.patch("/v1/me/fiscal", json={"nombre": "Ana Jardines SL", "code": code})
        self.assertEqual(r.json()["error"]["code"], "code_attempts")

    def test_en_cloud_run_sin_resend_no_se_puede(self):
        self.mail.stop()
        with mock.patch.dict(os.environ, {"K_SERVICE": "cuadrano-api"}), mock.patch("core.mailer.enviar", return_value=False):
            r = self.c.post("/v1/me/fiscal/code", json={"nif": NUEVO})
        self.mail.start()
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (503, "mail_unavailable"))

    def test_primer_nif_sin_codigo(self):
        from starlette.testclient import TestClient
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com")
        self.alta("bea@gmail.com", nif=None, cliente=otro)
        self.assertEqual(otro.patch("/v1/me/fiscal", json={"nif": "Y1234567X"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
