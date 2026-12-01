"""POST /invoices/reread: solo facturas por revisar, solo plan Pro, como mucho 20 por petición y 20 al día por cuenta.
BD temporal, nunca facturas.db; la lectura (core.pipeline.releer) va simulada."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_api import Base, PW


class Releer(Base):
    def setUp(self):
        # todo antes que Base.setUp: Base cambia sys.modules y el entorno y los deshace en su tearDown, que va antes que addCleanup
        import core.google_oauth, core.pipeline  # noqa: F401  (ya cargados: el parche no los mete en la ventana de sys.modules)
        e = mock.patch.dict(os.environ, {"FACTURAS_TESTING": "1"}); e.start(); self.addCleanup(e.stop)
        p = mock.patch("core.google_oauth.es_pro", return_value=True); p.start(); self.addCleanup(p.stop)
        self.leer = mock.patch("core.pipeline.releer", return_value="gasto"); self.leidas = self.leer.start(); self.addCleanup(self.leer.stop)
        super().setUp()
        self.cid = self.alta()["cliente_id"]
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.rev = self.factura(self.cid, tipo="revisar", confianza=0.3)
        self.ok = self.factura(self.cid, revisada=1)

    def post(self, ids):
        return self.c.post("/v1/invoices/reread", json={"ids": ids})

    def test_solo_las_por_revisar(self):
        r = self.post([self.rev, self.ok]); self.assertEqual(r.status_code, 200, r.text)
        j = r.json(); self.assertEqual((j["accepted"], j["skipped"], j["remainingToday"]), (1, 1, 19))
        self.assertEqual([c.args[2] for c in self.leidas.call_args_list], [self.rev])

    def test_se_ve_en_uso_y_no_cuenta_en_el_mes(self):
        antes = self.c.get("/v1/usage").json()
        self.assertEqual(antes["rereads"], {"today": 0, "limit": 20})
        self.post([self.rev])
        despues = self.c.get("/v1/usage").json()
        self.assertEqual(despues["rereads"]["today"], 1); self.assertEqual(despues["usadas"], antes["usadas"])

    def test_confirmada_sola_no(self):
        r = self.post([self.ok]); self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "not_in_review"))

    def test_maximo_por_peticion(self):
        r = self.post(list(range(1, 22))); self.assertEqual((r.status_code, r.json()["error"]["code"]), (400, "too_many"))

    def test_maximo_al_dia(self):
        self.sql("CREATE TABLE IF NOT EXISTS facturas_cambios (cliente_id INTEGER NOT NULL, factura_rowid INTEGER NOT NULL, ts REAL NOT NULL, accion TEXT NOT NULL, antes TEXT, despues TEXT)")
        for _ in range(20): self.sql("INSERT INTO facturas_cambios VALUES (?,?,?,?,NULL,NULL)", (self.cid, 1, time.time(), "releida"))
        r = self.post([self.rev]); self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "reread_limit"))
        self.leidas.assert_not_called()

    def test_solo_pro(self):
        with mock.patch("core.google_oauth.es_pro", return_value=False):
            r = self.post([self.rev])
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "plan_required")); self.leidas.assert_not_called()


if __name__ == "__main__":
    unittest.main()
