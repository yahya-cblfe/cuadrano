"""API solo por Cloudflare y lista para dos instancias: con API_PROXY_SECRET, lo que no trae X-Cuadrano-Proxy con el secreto
recibe 403 (la URL *.run.app) y la IP del cliente solo se cree desde cuadrano-proxy; la caché de facturas de la API dura 2 s;
y un escaneo se cancela aunque corra en la otra instancia (BD). BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, threading, time, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

SECRETO = "s3creto-de-prueba"


class SoloCloudflare(EscaneoBase):
    def test_sin_secreto_configurado_todo_pasa(self):
        self.assertEqual(self.c.get("/v1/public/founder-offer").status_code, 200)

    def test_con_secreto_solo_pasa_el_proxy(self):
        with mock.patch.dict(os.environ, {"API_PROXY_SECRET": SECRETO}):
            for h in ({}, {"X-Cuadrano-Proxy": "otro"}, {"X-Cuadrano-Proxy": ""}):
                with self.subTest(h=h):
                    r = self.c.get("/v1/public/founder-offer", headers=h)
                    self.assertEqual((r.status_code, r.json()["error"]["code"]), (403, "forbidden"))
            self.assertEqual(self.c.get("/v1/public/founder-offer", headers={"X-Cuadrano-Proxy": SECRETO}).status_code, 200)
            self.assertEqual(self.c.get("/v1/me", headers={"X-Cuadrano-Proxy": SECRETO}).status_code, 200)   # sesión del alta


class IpCliente(unittest.TestCase):
    def req(self, headers, via=False, host="35.191.0.1"):
        return SimpleNamespace(headers={k.lower(): v for k, v in headers.items()}, state=SimpleNamespace(via_proxy=via),
                               client=SimpleNamespace(host=host))

    def test_con_secreto_solo_la_ip_del_proxy(self):
        from api.base import ip
        with mock.patch.dict(os.environ, {"API_PROXY_SECRET": SECRETO}):
            self.assertEqual(ip(self.req({"X-Cuadrano-Client-IP": "81.2.3.4", "CF-Connecting-IP": "9.9.9.9"}, via=True)), "81.2.3.4")
            self.assertIsNone(ip(self.req({"X-Cuadrano-Client-IP": "81.2.3.4"}, via=False)))   # sin el secreto no se cree nada
            self.assertEqual(ip(self.req({"X-Cuadrano-Client-IP": "no-es-ip"}, via=True)), "35.191.0.1")

    def test_sin_secreto_como_siempre(self):
        from api.base import ip
        os.environ.pop("API_PROXY_SECRET", None)
        # directo a *.run.app (el último salto no es de Cloudflare): CF-Connecting-IP no se cree
        self.assertEqual(ip(self.req({"X-Forwarded-For": "1.2.3.4", "CF-Connecting-IP": "9.9.9.9"})), "1.2.3.4")


class Cache(unittest.TestCase):
    def test_la_api_usa_cache_corta(self):   # en un proceso nuevo, como en Cloud Run (python -m api.main)
        import subprocess
        raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = {k: v for k, v in os.environ.items() if k != "CACHE_TTL_S"}
        out = subprocess.run([sys.executable, "-W", "ignore", "-c", "import api.main, os; print(os.environ['CACHE_TTL_S'])"], cwd=raiz,
                             env={**env, "DATABASE_URL": "", "FACTURAS_TESTING": "1"}, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip().splitlines()[-1], "2", out.stderr[-500:])


class CancelarEnOtraInstancia(EscaneoBase):
    def test_cancelar_desde_la_otra_instancia(self):
        empezado, parado = threading.Event(), threading.Event()
        def colgado(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, **k):
            progreso(1, 9); empezado.set()
            for _ in range(400):
                if parar(): parado.set(); break
                time.sleep(0.02)
            return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=colgado):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(empezado.wait(5))
            j = self.F._JOBS.pop(jid)   # esta "instancia" no lo tiene en memoria: corre en la otra
            self.assertEqual(self.c.post("/v1/scan/cancel").json(), {"ok": True, "state": "cancelled"})
            self.assertTrue(parado.wait(6), "el hilo de la otra instancia no vio la cancelación")
            for _ in range(100):
                if j.get("finished") and j["state"] == "cancelled": break
                time.sleep(0.05)
            time.sleep(0.3)
            st = self.c.get("/v1/sources/google/scan").json()
            self.assertEqual((st["jobId"], st["state"]), (jid, "cancelled"))   # su último guardado no lo vuelve a 'running'
            self.assertEqual(self.c.post("/v1/scan/cancel").json(), {"ok": True, "state": "idle"})


if __name__ == "__main__":
    unittest.main()
