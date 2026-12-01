"""Apartar para impuestos, avisos de plazos y «este mes no hay». BD temporal, nunca facturas.db.

El 347 vence el último día de febrero del año siguiente (AEAT: durante febrero).
El 28 de febrero de 2026 es sábado, así que el plazo pasa al lunes 2 de marzo,
la misma regla de fin de semana que core.datos.plazo. No se mueven festivos.
"""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from datetime import date
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_api import Base, PW
from core.db import connect
from core.plazos import plazo_347
from core.datos import plazo


class Calendario(unittest.TestCase):
    def test_fechas_aeat_y_fin_de_semana(self):
        self.assertEqual(plazo(2025, 4), date(2026, 1, 30))   # viernes
        self.assertEqual(plazo(2026, 1), date(2026, 4, 20))    # lunes
        self.assertEqual(plazo_347(2025), date(2026, 3, 2))    # 28 feb 2026 sábado → lunes
        self.assertEqual(plazo_347(2024), date(2025, 2, 28))   # viernes, se queda


class Plazos(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta()
        self.cid = self.u["cliente_id"]
        self.c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": PW})

    def _dia(self, d):
        return mock.patch("api.facturas.hoy", return_value=d)

    def _ingreso_4t(self, **k):
        self.factura(self.cid, tipo="ingreso", fecha="2025-11-10", anio=2025, trimestre=4,
                     base=1000, iva=210, total=1210, emisor_nif="12345678Z", receptor_nif="B22222222", **k)

    def test_gratis_403(self):
        self.assertEqual(self.c.get("/v1/taxes/deadlines").status_code, 200)   # la prueba de Pro empieza al entrar
        self.sql("UPDATE pruebas_pro SET inicio=0")
        for r in (self.c.get("/v1/taxes/set-aside"), self.c.put("/v1/taxes/set-aside", json={"year": 2026, "q": 1, "amount": 1}),
                  self.c.get("/v1/taxes/deadlines")):
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "plan_required"), r.text)

    def test_enero_trae_4t_y_1t_y_febrero_solo_el_curso(self):
        self._ingreso_4t()
        self.factura(self.cid, tipo="revisar", fecha="2025-12-02", anio=2025, trimestre=4, base=10, iva=2.1, total=12.1,
                     cuadra=0, confianza=0.2, emisor_nif="")
        self.factura(self.cid, tipo="ingreso", fecha="2026-01-10", anio=2026, trimestre=1, base=100, iva=21, total=121,
                     emisor_nif="12345678Z", receptor_nif="B33333333")
        with self._dia(date(2026, 1, 15)):
            qs = self.c.get("/v1/taxes/set-aside").json()["quarters"]
        self.assertEqual([(q["year"], q["q"], q["estimated"]) for q in qs], [(2025, 4, False), (2026, 1, True)])
        q4, q1 = qs
        self.assertEqual(q4["deadline"], "2026-01-30")
        self.assertEqual(q4["m303"], 210.0)
        self.assertEqual(q4["m130"], 200.0)
        self.assertEqual(q4["total"], 410.0)
        self.assertEqual(q4["setAside"], 0.0)
        self.assertEqual(q4["toReview"], 1)
        self.assertEqual(q4["invoices"], 2)
        self.assertEqual((q1["m303"], q1["m130"], q1["total"], q1["estimated"]), (21.0, 20.0, 41.0, True))
        with self._dia(date(2026, 2, 5)):
            qs = self.c.get("/v1/taxes/set-aside").json()["quarters"]
        self.assertEqual([(q["year"], q["q"]) for q in qs], [(2026, 1)])

    def test_exento_sin_303_y_sociedad_sin_130(self):
        self._ingreso_4t()
        with self._dia(date(2026, 1, 15)):
            self.sql("UPDATE clientes SET regimen_iva='exento' WHERE id=?", (self.cid,))
            q4 = self.c.get("/v1/taxes/set-aside").json()["quarters"][0]
            self.assertEqual((q4["m303"], q4["m130"], q4["total"]), (0.0, 200.0, 200.0))
            modelos = [m["model"] for m in self.c.get("/v1/taxes/deadlines").json()["next"]["models"]]
            self.assertEqual(modelos, ["130"])
            self.sql("UPDATE clientes SET regimen_iva='general', tipo='sociedad' WHERE id=?", (self.cid,))
            q4 = self.c.get("/v1/taxes/set-aside").json()["quarters"][0]
            self.assertEqual((q4["m303"], q4["m130"], q4["total"]), (210.0, 0.0, 210.0))
            modelos = [m["model"] for m in self.c.get("/v1/taxes/deadlines").json()["next"]["models"]]
            self.assertEqual(modelos, ["303", "390"])

    def test_put_redondea_y_no_cruza_cuentas(self):
        with self._dia(date(2026, 1, 15)):
            self.assertEqual(self.c.put("/v1/taxes/set-aside", json={"year": 2025, "q": 4, "amount": -1}).status_code, 400)
            self.assertEqual(self.c.put("/v1/taxes/set-aside", json={"year": 2025, "q": 4, "amount": "diez"}).status_code, 400)
            r = self.c.put("/v1/taxes/set-aside", json={"year": 2025, "q": 4, "amount": 10.126})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(r.json()["setAside"], 10.13)
            self.assertEqual(r.json()["estimated"], False)
            guardado = [q for q in self.c.get("/v1/taxes/set-aside").json()["quarters"] if q["q"] == 4][0]
            self.assertEqual(guardado["setAside"], 10.13)
        from starlette.testclient import TestClient
        otro = TestClient(self.c.app, base_url="https://api.cuadrano.com")
        self.alta("bea@gmail.com", nif="X1234567L", cliente=otro)
        with self._dia(date(2026, 1, 15)):
            suyo = [q for q in otro.get("/v1/taxes/set-aside").json()["quarters"] if (q["year"], q["q"]) == (2025, 4)][0]
        self.assertEqual(suyo["setAside"], 0.0)

    def test_siguiente_plazo_303_y_luego_347(self):
        self._ingreso_4t()
        self.factura(self.cid, tipo="gasto", fecha="2025-11-11", anio=2025, trimestre=4, base=40, iva=8.4, total=48.4,
                     emisor_nif="", cuadra=1, confianza=0.95)
        with self._dia(date(2026, 1, 15)):
            nxt = self.c.get("/v1/taxes/deadlines").json()["next"]
        self.assertEqual((nxt["date"], nxt["year"], nxt["q"], nxt["daysLeft"]), ("2026-01-30", 2025, 4, 15))
        por = {m["model"]: m for m in nxt["models"]}
        self.assertEqual(list(por), ["303", "130", "390"])
        self.assertEqual(por["303"]["status"], "missing")
        self.assertEqual(por["303"]["missing"], {"toReview": 0, "noNif": 1})
        self.assertEqual(por["303"]["amount"], 201.6)   # 210 - 8.4
        self.assertEqual(por["390"]["amount"], 201.6)
        self.sql("DELETE FROM facturas WHERE cliente_id=? AND COALESCE(emisor_nif,'')=''", (self.cid,))
        with self._dia(date(2026, 1, 15)):
            limpio = {m["model"]: m["status"] for m in self.c.get("/v1/taxes/deadlines").json()["next"]["models"]}
        self.assertEqual(limpio, {"303": "ready", "130": "ready", "390": "ready"})
        with self._dia(date(2026, 2, 10)):
            nxt = self.c.get("/v1/taxes/deadlines").json()["next"]
        self.assertEqual((nxt["date"], nxt["year"], nxt["q"], nxt["daysLeft"]), ("2026-03-02", 2025, None, 20))
        self.assertEqual([m["model"] for m in nxt["models"]], ["347"])

    def test_correo_10_y_3_dias_una_vez_y_sin_correo_si_esta_apagado(self):
        from core.plazos import avisar_plazos
        self._ingreso_4t()
        with mock.patch("core.mailer.enviar", return_value=True) as enviar:
            c = connect(self.path)
            try:
                self.assertEqual(avisar_plazos(c, date(2026, 1, 20)), 3)   # 303, 130 y 390, a 10 días del 30 ene
                self.assertEqual(avisar_plazos(c, date(2026, 1, 20)), 0)
            finally:
                c.close()
            self.assertEqual(enviar.call_count, 3)
            self.assertEqual({a.args[0] for a in enviar.call_args_list}, {"ana@gmail.com"})
            cuerpo = enviar.call_args_list[0].args[2]
            self.assertIn("Cuadrano", cuerpo)
            self.assertIn("Ajustes › Preferencias", cuerpo)
            self.assertTrue(cuerpo.strip().endswith("Cuadrano"))
        avisos = self.c.get("/v1/notifications").json()["items"]
        self.assertEqual(len(avisos), 3)
        self.assertTrue(all(a["kind"] == "plazo" and a["link"] == "/impuestos" for a in avisos))
        self.assertTrue(any("modelo 303" in a["title"] for a in avisos))
        self.c.patch("/v1/notifications/prefs", json={"email": False})
        with mock.patch("core.mailer.enviar", return_value=True) as enviar:
            c = connect(self.path)
            try:
                self.assertEqual(avisar_plazos(c, date(2026, 1, 27)), 3)   # umbral de 3 días, solo en la app
            finally:
                c.close()
            enviar.assert_not_called()
        self.assertEqual(self.sql("SELECT count(*) FROM avisos WHERE cliente_id=? AND tipo='plazo'", (self.cid,))[0][0], 6)
        self.assertTrue(any("3 días" in r[0] for r in self.sql("SELECT titulo FROM avisos WHERE cliente_id=? AND tipo='plazo'", (self.cid,))))

    def test_gratis_no_recibe_el_correo_y_un_fallo_no_rompe(self):
        from core.plazos import avisar_plazos
        from integrations.sync_server import avisar_tras_sync
        self.assertEqual(self.c.get("/v1/taxes/deadlines").status_code, 200)
        self.sql("UPDATE pruebas_pro SET inicio=0")
        with mock.patch("core.mailer.enviar", return_value=True) as enviar:
            c = connect(self.path)
            try:
                self.assertEqual(avisar_plazos(c, date(2026, 1, 20)), 0)
            finally:
                c.close()
            enviar.assert_not_called()
        with mock.patch("core.plazos.avisar_plazos", side_effect=RuntimeError("bd")):
            avisar_tras_sync()   # la hora sigue

    def test_none_this_period_solo_ese_periodo(self):
        cid = self.cid
        for i, f in enumerate(["2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15"]):
            self.factura(cid, hash=f"m{i}", fecha=f, anio=2026, trimestre=(int(f[5:7]) - 1) // 3 + 1,
                         tipo="gasto", base=100, iva=0, total=100, emisor_nombre="Luz", emisor_nif="B12345674", cuadra=1, confianza=0.95)
        with mock.patch("core.recurrentes.fecha_hoy", return_value=date(2026, 6, 1)):
            avisos = self.c.get("/v1/reminders").json()
            self.assertEqual(len(avisos), 1)
            self.assertEqual(avisos[0]["period"], "mayo 2026")
            clave = avisos[0]["key"]
            r = self.c.post(f"/v1/reminders/{clave}/dismiss", json={"period": "mayo 2026", "action": "none_this_period"})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.c.get("/v1/reminders").json(), [])
        with mock.patch("core.recurrentes.fecha_hoy", return_value=date(2026, 7, 1)):
            otra = self.c.get("/v1/reminders").json()
        self.assertEqual([a["period"] for a in otra], ["junio 2026"])


if __name__ == "__main__":
    unittest.main()
