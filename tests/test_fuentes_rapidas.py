"""Escanear ahora y el interruptor del escaneo diario hacen pocas consultas (antes ~10 y ~17 conexiones por petición:
con la BD remota cada una cuesta decenas de ms). BD temporal; sin Google ni IA reales."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

MAX_CONEXIONES = 4


class Conexiones(EscaneoBase):
    def contar(self, fn):
        import core.pipeline as P
        real, n = P.connect, []
        def cnt(*a, **k): n.append(1); return real(*a, **k)
        with mock.patch.object(P, "connect", cnt), mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: time.sleep(0.3) or {}):
            r = fn()
        return r, len(n)

    def test_escanear_ahora_pocas_conexiones(self):
        r, n = self.contar(lambda: self.c.post("/v1/sources/google/sync"))
        self.assertEqual(r.status_code, 200); self.assertLessEqual(n, MAX_CONEXIONES + 1, n)   # +1: la del propio hilo
        self.esperar(r.json()["jobId"])

    def test_interruptor_pocas_conexiones_y_devuelve_la_fuente(self):
        r, n = self.contar(lambda: self.c.patch("/v1/sources/google", json={"active": False}))
        self.assertEqual(r.status_code, 200, r.text); self.assertLessEqual(n, MAX_CONEXIONES + 2, n)
        self.assertIs(r.json()["scanEnabled"], False); self.assertEqual(r.json()["id"], "google")
        r, n = self.contar(lambda: self.c.patch("/v1/sources/google", json={"active": True, "scanHour": 9}))
        self.assertIs(r.json()["scanEnabled"], True); self.assertEqual(r.json()["scanHour"], 9)

    def test_fuente_google_no_conectada_da_404(self):
        self.sql("DELETE FROM google_tokens WHERE cliente_id=?", (self.cid,))
        self.assertEqual(self.c.post("/v1/sources/google/sync").status_code, 404)
        self.assertEqual(self.c.patch("/v1/sources/google", json={"active": False}).status_code, 404)

    def test_limite_gratis_libera_la_reserva(self):
        """Google ya es solo Pro (403 antes del límite semanal): el límite sigue para las demás fuentes (aquí IMAP, simulada)."""
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}), mock.patch("core.ia_limites._plan", return_value="free"), \
             mock.patch.object(self.F, "_una", return_value={"id": "imap", "type": "imap"}):
            self.assertEqual(self.c.post("/v1/sources/imap/sync").status_code, 200)
            self.esperar(next(iter(self.F._JOBS)))
            r = self.c.post("/v1/sources/imap/sync")
        self.assertEqual(r.status_code, 429); self.assertEqual(r.json()["error"]["code"] if "error" in r.json() else r.json().get("code"), "scan_limit")
        self.assertFalse(any(j["state"] == "running" for j in self.F._JOBS.values()))   # la reserva no queda colgada


if __name__ == "__main__":
    unittest.main()
