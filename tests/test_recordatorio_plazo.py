"""Aviso público del plazo (calculadora 303/130): alta, duplicado, correo inválido, baja y el job de la hora.
BD temporal. Nunca facturas.db."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from datetime import date
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from starlette.testclient import TestClient
from core.db import connect, init_db

ORIGEN = {"Origin": "https://cuadrano.com"}


class Recordatorio(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = str(self.tmp / "api.db")
        init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {
            "FACTURAS_DB": self.path, "FACTURAS_TESTING": "1", "DATABASE_URL": "",
            "API_PUBLIC_URL": "https://api.cuadrano.com/v1", "API_APP_URL": "https://app.cuadrano.com",
            "RESEND_API_KEY": "re_test",
        })
        self.env.start()
        self.correos = []

        def enviar(para, asunto, texto):
            self.correos.append((para, asunto, texto))
            return True

        self.mail = mock.patch("core.mailer.enviar", side_effect=enviar)
        self.mail.start()
        from api.main import crear_app
        self.c = TestClient(crear_app(), base_url="https://api.cuadrano.com")

    def tearDown(self):
        from core import esquema
        esquema.LISTO = False
        self.mail.stop()
        self.env.stop()

    def sql(self, q, p=()):
        c = connect(self.path)
        try:
            r = c.execute(q, p).fetchall()
            c.commit()
            return r
        finally:
            c.close()

    def alta(self, email="ana@example.com", **extra):
        body = {"email": email, "consentimiento": True, **extra}
        return self.c.post("/v1/recordatorio-plazo", json=body, headers=ORIGEN)

    def token_de(self, email="ana@example.com"):
        return self.sql("SELECT token FROM recordatorios_plazo WHERE email=?", (email,))[0][0]

    def test_opt_in_duplicado_y_correo_invalido(self):
        r = self.alta()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["estado"], "pendiente")
        self.assertEqual(r.headers["access-control-allow-origin"], "https://cuadrano.com")
        filas = self.sql("SELECT email, confirmed, unsubscribed FROM recordatorios_plazo")
        self.assertEqual(filas, [("ana@example.com", None, None)])
        self.assertEqual(len(self.correos), 1)
        self.assertIn("confirmar?token=", self.correos[0][2])
        self.assertIn(self.token_de(), self.correos[0][2])

        otra = self.alta()
        self.assertEqual(otra.status_code, 200)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM recordatorios_plazo")[0][0], 1)
        self.assertEqual(len(self.correos), 2)

        for malo in ("", "no-es-correo", "a@b", "a@mailinator.com"):
            x = self.alta(malo)
            self.assertEqual(x.status_code, 400, malo)
            self.assertEqual(x.json()["error"]["code"], "invalid_email")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM recordatorios_plazo")[0][0], 1)
        sin = self.c.post("/v1/recordatorio-plazo", json={"email": "b@example.com"}, headers=ORIGEN)
        self.assertEqual(sin.status_code, 400)
        self.assertEqual(sin.json()["error"]["code"], "consent_required")

    def test_confirmar_baja_y_el_job_solo_a_confirmados_una_vez(self):
        from core.recordatorio_plazo import avisar
        self.alta("una@example.com")
        self.alta("dos@example.com")
        tok_una, tok_dos = self.token_de("una@example.com"), self.token_de("dos@example.com")
        ok = self.c.get(f"/v1/recordatorio-plazo/confirmar?token={tok_una}")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("Aviso confirmado", ok.text)
        self.assertIsNotNone(self.sql("SELECT confirmed FROM recordatorios_plazo WHERE email=?", ("una@example.com",))[0][0])
        self.assertIsNone(self.sql("SELECT confirmed FROM recordatorios_plazo WHERE email=?", ("dos@example.com",))[0][0])

        baja = self.c.get(f"/v1/recordatorio-plazo/baja?token={tok_dos}")
        self.assertEqual(baja.status_code, 200)
        self.assertIsNotNone(self.sql("SELECT unsubscribed FROM recordatorios_plazo WHERE email=?", ("dos@example.com",))[0][0])
        self.assertEqual(self.c.get("/v1/recordatorio-plazo/baja?token=no-existe").status_code, 400)

        antes = len(self.correos)
        c = connect(self.path)
        try:
            self.assertEqual(avisar(c, date(2026, 10, 12)), 0)
            self.assertEqual(avisar(c, date(2026, 10, 13)), 1)
            self.assertEqual(avisar(c, date(2026, 10, 13)), 0)
            self.assertEqual(avisar(c, date(2026, 10, 14)), 0)
        finally:
            c.close()
        nuevos = self.correos[antes:]
        self.assertEqual(len(nuevos), 1)
        self.assertEqual(nuevos[0][0], "una@example.com")
        self.assertIn("baja?token=", nuevos[0][2])
        self.assertNotIn("confirmar?token=", nuevos[0][2])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM recordatorios_plazo_envios")[0][0], 1)

        c = connect(self.path)
        try:
            self.assertEqual(avisar(c, date(2027, 1, 25)), 1)
        finally:
            c.close()
        self.assertEqual(self.correos[-1][0], "una@example.com")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM recordatorios_plazo_envios")[0][0], 2)

    def test_limite_por_ip_y_origen(self):
        for i in range(5):
            self.assertEqual(self.alta(f"u{i}@example.com").status_code, 200)
        sexto = self.alta("u5@example.com")
        self.assertEqual(sexto.status_code, 429)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM recordatorios_plazo")[0][0], 5)
        ajeno = self.c.post("/v1/recordatorio-plazo", json={"email": "z@example.com", "consentimiento": True},
                            headers={"Origin": "https://evil.example"})
        self.assertEqual(ajeno.status_code, 403)

    def test_la_hora_llama_al_aviso(self):
        from integrations import sync_server
        with mock.patch("core.recordatorio_plazo.avisar", return_value=2) as aviso:
            sync_server.avisar_recordatorios_publicos()
        aviso.assert_called_once()


if __name__ == "__main__":
    unittest.main()
