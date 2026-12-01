"""Avisos al usuario tras un escaneo con facturas nuevas (core.avisos): en la app siempre; por correo solo en el automático
y si no lo ha desactivado; GET /notifications, POST /notifications/read y PATCH /notifications/prefs. BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_api import Base, PW
from core import avisos
from core.db import connect


class Avisos(Base):
    def setUp(self):
        super().setUp()
        self.cid = self.alta()["cliente_id"]
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})
        self.inicio = time.time() - 5
        alta = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.factura(self.cid, tipo="ingreso", alta=alta); self.factura(self.cid, tipo="gasto", alta=alta)
        self.factura(self.cid, tipo="revisar", confianza=0.3, alta=alta)
        m = mock.patch("core.mailer.enviar", return_value=True); self.enviar = m.start(); self.addCleanup(m.stop)

    def escaneo(self, manual):
        c = connect(self.path)
        try: avisos.tras_escaneo(c, self.cid, 3, self.inicio, manual=manual)
        finally: c.close()

    def test_automatico_aviso_y_correo(self):
        self.escaneo(manual=False)
        j = self.c.get("/v1/notifications").json()
        self.assertEqual(len(j["items"]), 1); self.assertIn("3 facturas nuevas", j["items"][0]["title"])
        self.assertIn("1 ingreso, 1 gasto y 1 por revisar", j["items"][0]["text"]); self.assertEqual(j["items"][0]["link"], "/facturas/revision")
        self.assertEqual(self.enviar.call_count, 1); self.assertEqual(self.enviar.call_args.args[0], "ana@gmail.com")
        self.assertEqual(self.c.post("/v1/notifications/read", json={"id": j["items"][0]["id"]}).json()["read"], 1)
        self.assertEqual(self.c.get("/v1/notifications").json()["items"], [])

    def test_manual_sin_correo(self):
        self.escaneo(manual=True)
        self.assertEqual(len(self.c.get("/v1/notifications").json()["items"]), 1); self.enviar.assert_not_called()

    def test_correo_desactivado(self):
        self.assertTrue(self.c.get("/v1/notifications").json()["prefs"]["email"])
        self.assertEqual(self.c.patch("/v1/notifications/prefs", json={"email": False}).status_code, 200)
        self.escaneo(manual=False)
        self.enviar.assert_not_called(); self.assertFalse(self.c.get("/v1/notifications").json()["prefs"]["email"])

    def test_cuentas_para_el_emergente(self):
        self.escaneo(manual=True)
        self.assertEqual(self.c.get("/v1/notifications").json()["items"][0]["counts"], {"ingreso": 1, "gasto": 1, "revisar": 1})

    def test_telegram_se_juntan(self):
        c = connect(self.path)
        try:
            ids = [r[0] for r in c.execute("SELECT rowid FROM facturas WHERE cliente_id=? ORDER BY rowid", (self.cid,)).fetchall()]
            for fid in ids: avisos.tras_entrada(c, self.cid, fid, "telegram")
            avisos.tras_entrada(c, self.cid, ids[0], "email")
        finally: c.close()
        items = self.c.get("/v1/notifications").json()["items"]
        self.assertEqual(len(items), 2); self.enviar.assert_not_called()
        tg = next(i for i in items if i["kind"] == "telegram")
        self.assertEqual(tg["title"], "3 facturas nuevas desde Telegram"); self.assertEqual(tg["counts"], {"ingreso": 1, "gasto": 1, "revisar": 1})
        self.assertEqual(tg["link"], "/facturas/revision")

    def test_sin_facturas_nuevas_nada(self):
        c = connect(self.path)
        try: avisos.tras_escaneo(c, self.cid, 0, self.inicio, manual=False)
        finally: c.close()
        self.assertEqual(self.c.get("/v1/notifications").json()["items"], []); self.enviar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
