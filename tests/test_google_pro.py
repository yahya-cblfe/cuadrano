"""Gmail/Drive solo con el plan Pro (el Gratis conecta su correo por IMAP) y el escaneo diario de cada cuenta: activo o no
y a su hora (Europe/Madrid), una vez al día; «Sincronizar ahora» no mira la hora. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.google_oauth as G
import core.pipeline as P
from core import auth
from core.db import connect, init_db

MAD = ZoneInfo("Europe/Madrid")


class Base(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "g.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path}); self.env.start()
        os.environ.pop("GOOGLE_SYNC_ENABLED", None)
        self.uid = auth.register("ana@gmail.com", "contraseña123", "12345678Z", db=self.path)
        self.con = init_db(connect(self.path))
        self.cid = self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (self.uid,)).fetchone()[0]

    def tearDown(self):
        self.con.close(); self.env.stop()

    def token(self):
        self.con.execute("INSERT INTO google_tokens (cliente_id, token_enc, updated_at) VALUES (?, 'enc', 'x')", (self.cid,)); self.con.commit()

    def a_las(self, h, m=5, dia=22):
        return mock.patch.object(G, "datetime", wraps=datetime, now=lambda tz=None: datetime(2026, 10, dia, h, m, tzinfo=MAD))


class Plan(Base):
    def test_free_cannot_connect_or_scan(self):
        self.assertFalse(G.puede_conectar(self.con, self.cid))
        with self.assertRaises(PermissionError): G.url_autorizacion(self.cid, self.con)
        self.token()   # conectado de cuando era Pro
        self.assertFalse(G.puede_conectar(self.con, self.cid)); self.assertFalse(G.toca_escanear(self.con, self.cid, manual=True))
        auth.set_plan(self.uid, "pro", db=self.path)
        self.assertTrue(G.puede_conectar(self.con, self.cid)); self.assertTrue(G.toca_escanear(self.con, self.cid, manual=True))


class Programa(Base):
    def setUp(self):
        super().setUp(); auth.set_plan(self.uid, "pro", db=self.path); self.token()

    def test_default_7am_once_a_day(self):
        self.assertEqual(G.programa(self.con, self.cid), (True, 7))
        with self.a_las(6): self.assertFalse(G.toca_escanear(self.con, self.cid))
        with self.a_las(7): self.assertTrue(G.toca_escanear(self.con, self.cid))
        self.con.execute("UPDATE clientes SET last_sync_gmail=? WHERE id=?", (datetime(2026, 10, 22, 5, 1, tzinfo=ZoneInfo("UTC")).isoformat(), self.cid)); self.con.commit()
        with self.a_las(7, 40): self.assertFalse(G.toca_escanear(self.con, self.cid))   # ya hoy (7:01 en Madrid)
        with self.a_las(7, dia=23): self.assertTrue(G.toca_escanear(self.con, self.cid))

    def test_minutos_y_se_recupera_si_se_pasa(self):
        """14:30: no antes; a las 14:30 o más tarde ese mismo día (el trabajo va a en punto: lo hace a las 15:00), una vez."""
        self.con.execute("UPDATE clientes SET google_scan_hora=14, google_scan_minuto=30 WHERE id=?", (self.cid,)); self.con.commit()
        self.assertEqual(G.programa_hm(self.con, self.cid), (True, 14, 30))
        with self.a_las(14): self.assertFalse(G.toca_escanear(self.con, self.cid))
        with self.a_las(14, 30): self.assertTrue(G.toca_escanear(self.con, self.cid))
        with self.a_las(15): self.assertTrue(G.toca_escanear(self.con, self.cid))

    def test_varias_horas_al_dia(self):
        """07:00 y 19:00: una vez por cada hora; tras escanear a las 19:05, nada más hasta mañana."""
        self.con.execute("UPDATE clientes SET google_scan_horas='19:00,07:00' WHERE id=?", (self.cid,)); self.con.commit()
        self.assertEqual(G.horarios(self.con, self.cid), [(7, 0), (19, 0)])
        hecho = lambda h, m: (self.con.execute("UPDATE clientes SET last_sync_gmail=? WHERE id=?", (datetime(2026, 10, 22, h, m, tzinfo=MAD).isoformat(), self.cid)), self.con.commit())  # noqa: E731
        with self.a_las(6): self.assertFalse(G.toca_escanear(self.con, self.cid))
        with self.a_las(7): self.assertTrue(G.toca_escanear(self.con, self.cid))
        hecho(7, 5)
        with self.a_las(12): self.assertFalse(G.toca_escanear(self.con, self.cid))
        with self.a_las(19): self.assertTrue(G.toca_escanear(self.con, self.cid))
        hecho(19, 5)
        with self.a_las(22): self.assertFalse(G.toca_escanear(self.con, self.cid))

    def test_normalizar_horas(self):
        self.assertEqual(G.normalizar_horas(["19:20", "07:00", "07:10", "23:59"]), [(7, 0), (19, 15), (23, 45)])
        with self.assertRaises(ValueError): G.normalizar_horas(["25:00"])
        with self.assertRaises(ValueError): G.normalizar_horas(["siete"])

    def test_own_hour_and_off(self):
        self.con.execute("UPDATE clientes SET google_scan_hora=21 WHERE id=?", (self.cid,)); self.con.commit()
        with self.a_las(7): self.assertFalse(G.toca_escanear(self.con, self.cid))
        with self.a_las(21): self.assertTrue(G.toca_escanear(self.con, self.cid))
        self.con.execute("UPDATE clientes SET google_scan_activo=0 WHERE id=?", (self.cid,)); self.con.commit()
        with self.a_las(21): self.assertFalse(G.toca_escanear(self.con, self.cid))
        self.assertTrue(G.toca_escanear(self.con, self.cid, manual=True))   # «Sincronizar ahora» sí

    def test_hourly_job_only_scans_at_the_hour(self):
        with mock.patch.dict(os.environ, {"GOOGLE_SCAN": "on"}), mock.patch.object(P, "login") as login, \
             mock.patch.object(P, "sync_gmail"), mock.patch.object(P, "sync_drive"):
            login.return_value.scopes = []
            with self.a_las(6): P.sincronizar(self.con, log=lambda *a, **k: None)
            login.assert_not_called()
            with self.a_las(7): P.sincronizar(self.con, log=lambda *a, **k: None)
            login.assert_called_once()


class Api(Base):
    def test_schedule_via_api(self):
        auth.set_plan(self.uid, "pro", db=self.path); self.token()
        os.environ["GOOGLE_SCAN"] = "on"   # (restaurado por el patch.dict del setUp)
        from starlette.testclient import TestClient
        from api.main import crear_app
        c = TestClient(crear_app(), base_url="https://api.cuadrano.com")
        self.assertEqual(c.post("/v1/auth/login", json={"email": "ana@gmail.com", "password": "contraseña123"}).status_code, 200)
        g = next(s for s in c.get("/v1/sources").json() if s["id"] == "google")
        self.assertEqual((g["scanEnabled"], g["scanHour"]), (True, 7))
        g = c.patch("/v1/sources/google", json={"scanHour": 21, "active": False}).json()
        self.assertEqual((g["scanEnabled"], g["scanHour"], g["detail"]), (False, 21, "Escaneo diario desactivado"))
        self.assertEqual(c.patch("/v1/sources/google", json={"scanHour": 30}).status_code, 400)
        auth.set_plan(self.uid, "free", db=self.path)
        g = next(s for s in c.get("/v1/sources").json() if s["id"] == "google")
        self.assertEqual((g["active"], g["detail"]), (False, "Gmail y Drive: solo con el plan Pro"))
        self.assertFalse(c.get("/v1/me").json()["founder"])


if __name__ == "__main__":
    unittest.main()
