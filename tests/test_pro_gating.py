"""Gmail, Drive y Telegram son del plan Pro (también la prueba de 14 días): una cuenta Gratis recibe 403 plan_required al
conectar o sincronizar, ve esas fuentes con locked:true y /me dice canUseSources=false y basePlan=gratis. GET /v1/usage:
limits.mes es el de core.pipeline.FACTURAS_MES para su plan y solo cuentan las facturas válidas, por fuente."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base as _ApiBase
from core.pipeline import FACTURAS_MES


class Planes(_ApiBase):
    def setUp(self):
        super().setUp()
        self.e2 = mock.patch.dict(os.environ, {"GOOGLE_SYNC_ENABLED": "on", "GOOGLE_SCAN": "on"}); self.e2.start()
        self.u = self.alta(); self.cid = self.u["cliente_id"]

    def tearDown(self):
        self.e2.stop(); super().tearDown()

    def gratis(self): self.sql("UPDATE pruebas_pro SET inicio=0")   # prueba gastada: plan Gratis de verdad
    def pro(self): self.gratis(); self.sql("UPDATE usuarios SET plan='pro' WHERE id=?", (self.u["id"],))

    def bloqueada(self, r) -> bool:
        """403 plan_required en JSON, o (conectar Google: el navegador la abre de primer nivel) 302 a Ajustes con error=plan_required."""
        if r.status_code == 302: return "error=plan_required" in r.headers.get("location", "")
        return r.status_code == 403 and r.json().get("error", {}).get("code") == "plan_required"

    def llamadas(self):
        return {"google/connect": self.c.get("/v1/sources/google/connect", follow_redirects=False),
                "google/sync": self.c.post("/v1/sources/google/sync"),
                "telegram/link": self.c.post("/v1/sources/telegram/link")}

    def test_gratis_403_plan_required(self):
        self.gratis()
        for k, r in self.llamadas().items():
            with self.subTest(k):
                self.assertTrue(self.bloqueada(r), (r.status_code, r.text, r.headers.get("location")))

    def test_pro_y_prueba_no_reciben_plan_required(self):
        for como in ("prueba", "pro"):
            if como == "pro": self.pro()
            for k, r in self.llamadas().items():
                with self.subTest(como=como, llamada=k):
                    self.assertFalse(self.bloqueada(r), (r.status_code, r.text, r.headers.get("location")))

    def test_me(self):
        me = self.c.get("/v1/me").json()   # alta nueva con NIF: prueba de 14 días en marcha
        self.assertEqual((me["canUseSources"], me["basePlan"], me["plan"]), (True, "gratis", "pro"))
        self.gratis(); me = self.c.get("/v1/me").json()
        self.assertEqual((me["canUseSources"], me["basePlan"]), (False, "gratis"))
        self.pro(); me = self.c.get("/v1/me").json()
        self.assertEqual((me["canUseSources"], me["basePlan"]), (True, "pro"))

    def test_fuentes_bloqueadas_en_gratis(self):
        self.sql("INSERT INTO google_tokens (cliente_id, token_enc, email) VALUES (?, 'x', 'ana@gmail.com')", (self.cid,))
        self.gratis()
        f = {s["id"]: s for s in self.c.get("/v1/sources").json()}
        self.assertIs(f["google"].get("locked"), True); self.assertIs(f["telegram"].get("locked"), True)
        self.pro()
        f = {s["id"]: s for s in self.c.get("/v1/sources").json()}
        self.assertFalse(f["google"].get("locked")); self.assertFalse(f["telegram"].get("locked"))

    def test_usage_limite_y_fuentes(self):
        self.gratis()
        self.assertEqual(self.c.get("/v1/usage").json()["limits"], {"mes": FACTURAS_MES["free"]})
        for origen in ("upload", "drive", "gmail", "telegram", "email", "imap"): self.factura(self.cid, origen=origen, alta="2099-01-01T00:00:00Z")
        for tipo in ("descartada", "duplicada", "no_factura", "descartar"): self.factura(self.cid, origen="drive", tipo=tipo)
        r = self.c.get("/v1/usage").json()
        self.assertEqual(r["all"], {"total": 6, "manual": 1, "drive": 1, "gmail": 1, "telegram": 1, "email": 2})
        self.pro()
        self.assertEqual(self.c.get("/v1/usage").json()["limits"], {"mes": FACTURAS_MES["pro"]})


if __name__ == "__main__":
    unittest.main()
