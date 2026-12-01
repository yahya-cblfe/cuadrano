"""Límites guardados en la BD (no en la sesión de Streamlit): 2FA, código del correo e intentos de conectar IMAP."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import auth
from core.db import connect, init_db


class Base(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "r.db"); init_db(connect(self.db)).close()
        self.uid = auth.register("ana@empresa.es", "Clave-larga-2026", "12345678Z", db=self.db)


class DosPasos(Base):
    def setUp(self):
        super().setUp()
        sec, _ = auth.totp_nuevo(self.uid, db=self.db)
        self.sec = sec
        self.rec = auth.totp_activar(self.uid, auth._totp(sec, int(time.time() // 30)), db=self.db)

    def test_locks_after_max_failures_even_with_a_good_code(self):
        for _ in range(auth.MAX_2FA): self.assertFalse(auth.segundo_paso(self.uid, "000000", db=self.db))
        self.assertTrue(auth.demasiados_2fa(self.uid, db=self.db))
        self.assertFalse(auth.segundo_paso(self.uid, self.rec[0], db=self.db))   # bloqueado: ni el código de recuperación
        self.assertTrue(auth.login("ana@empresa.es", "Clave-larga-2026", db=self.db))   # volver a entrar no lo reinicia
        self.assertTrue(auth.demasiados_2fa(self.uid, db=self.db))

    def test_window_expires_and_success_resets(self):
        for _ in range(auth.MAX_2FA): auth.segundo_paso(self.uid, "000000", db=self.db)
        with mock.patch("time.time", return_value=time.time() + auth.VENTANA_2FA + 1):
            self.assertFalse(auth.demasiados_2fa(self.uid, db=self.db))
            self.assertTrue(auth.segundo_paso(self.uid, self.rec[1], db=self.db))


class CodigoCorreo(Base):
    def test_resending_does_not_reset_the_hourly_limit(self):
        with mock.patch("core.mailer.enviar", return_value=True):
            fallos = 0
            for _ in range(auth.MAX_CODIGOS_HORA):
                self.assertTrue(auth.enviar_codigo(self.uid, db=self.db))
                for _ in range(2):
                    if fallos < auth.MAX_FALLOS_CODIGO_HORA:
                        self.assertEqual(auth.verificar_codigo(self.uid, "x", db=self.db), "Código incorrecto."); fallos += 1
            self.assertFalse(auth.enviar_codigo(self.uid, db=self.db))   # máx. códigos por hora
        self.assertIn("Demasiados", auth.verificar_codigo(self.uid, "123456", db=self.db))

    def test_hourly_counters_survive_the_login_cleanup(self):
        with mock.patch("core.mailer.enviar", return_value=True):
            for _ in range(auth.MAX_CODIGOS_HORA): auth.enviar_codigo(self.uid, db=self.db)
            with mock.patch("time.time", return_value=time.time() + auth.VENTANA + 60):
                auth.bloqueado("ana@empresa.es", db=self.db)   # limpia lo viejo, pero no los contadores por hora
                self.assertFalse(auth.enviar_codigo(self.uid, db=self.db))


class ConectarIMAP(unittest.TestCase):
    def test_connection_attempts_are_capped_per_account(self):
        from cryptography.fernet import Fernet
        from core import imap_sync as I
        path = os.path.join(tempfile.mkdtemp(), "i.db"); con = init_db(connect(path))
        cid = con.execute("INSERT INTO clientes (nombre, nif) VALUES ('A', 'B12345678')").lastrowid; con.commit()
        llamadas = []
        def abrir(h, p): llamadas.append(h); raise I.ErrorIMAP("red", h)
        with mock.patch.dict(os.environ, {"TOKEN_ENC_KEY": Fernet.generate_key().decode()}), mock.patch.object(I, "_abrir", abrir):
            for _ in range(I.MAX_CONEXIONES_HORA): I.conectar(cid, "ana@gmail.com", "clave", con=con)
            r = I.conectar(cid, "ana@gmail.com", "clave", con=con)
        self.assertEqual(len(llamadas), I.MAX_CONEXIONES_HORA)
        self.assertFalse(r["ok"]); self.assertIn("Demasiados", r["error"])
        con.close()


if __name__ == "__main__":
    unittest.main()
