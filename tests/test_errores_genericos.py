"""Los 500 de cuadrano-sync/pay no dicen qué excepción hubo (el detalle va solo al log)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import json, os, sys, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("SERVER_ROUTES", "all")
import integrations.sync_server as S


class Errores(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"INBOUND_EMAIL_SECRET": "s" * 40, "SYNC_SECRET": "t" * 40}); self.env.start()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.env.stop()

    def post(self, ruta, cab):
        req = urllib.request.Request(self.url + ruta, data=b"raw", headers=cab, method="POST")
        try:
            with urllib.request.urlopen(req) as r: return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_inbound_500_is_generic(self):
        with mock.patch("core.inbound_email.procesar_email", side_effect=KeyError("ruta/interna secreta")), \
             self.assertLogs("sync_server", "ERROR"):
            code, body = self.post("/inbound/email", {"X-Inbound-Secret": "s" * 40, "X-Destino": "x"})
        self.assertEqual(code, 500)
        self.assertEqual(json.loads(body), {"error": "error interno"}); self.assertNotIn("KeyError", body)

    def test_inbound_without_secret_is_403(self):
        self.assertEqual(self.post("/inbound/email", {"X-Inbound-Secret": "mal"})[0], 403)


if __name__ == "__main__":
    unittest.main()
