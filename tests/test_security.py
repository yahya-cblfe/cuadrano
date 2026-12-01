"""Registro con reglas, código por correo, verificación en dos pasos (TOTP + recuperación), preferencias y borrar la cuenta."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import hashlib, os, sqlite3, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import auth
from core.db import connect, init_db


class Base(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "sec.db"); init_db(connect(self.db)).close()

    def reg(self, email="ana@empresa.es", pw="clave-segura-2026", nif="12345678Z", **kw):
        return auth.register(email, pw, nif, db=self.db, **kw)


class Registro(Base):
    def test_rules(self):
        for args, msg in ((("ana@empresa.es", "corta1"), "10 caracteres"), (("ana@empresa.es", "soloLetrasLargas"), "letras y números"),
                          (("ana@empresa.es", "1234567890"), "letras y números"), (("ana@mailinator.com", "clave-segura-2026"), "correo real"),
                          (("anagarcia@empresa.es", "anagarcia-2026"), "fácil de adivinar")):
            with self.assertRaises(ValueError) as e: self.reg(*args)
            self.assertIn(msg, str(e.exception))
        with self.assertRaises(ValueError) as e: self.reg(nif="12345678A")
        self.assertIn("NIF/CIF no es válido", str(e.exception))

    def test_rate_limit_per_ip(self):
        nifs = ["12345678Z", "87654321X", "B12345674", "X1234567L", "A41022781", "B00000000"]
        for i in range(auth.MAX_REGISTROS_IP):
            self.reg(email=f"u{i}@empresa.es", nif=nifs[i], ip="1.2.3.4")
        with self.assertRaises(ValueError) as e: self.reg(email="otra@empresa.es", nif=nifs[5], ip="1.2.3.4")
        self.assertIn("Demasiados registros", str(e.exception))


class CodigoCorreo(Base):
    def test_verify_flow(self):
        uid = self.reg(verificado=False)
        self.assertFalse(auth.email_verificado(uid, db=self.db))
        enviados = []
        with mock.patch("core.mailer.enviar", side_effect=lambda to, subj, body: enviados.append(subj) or True):
            self.assertTrue(auth.enviar_codigo(uid, db=self.db))
        cod = enviados[0][:6]
        self.assertEqual(auth.verificar_codigo(uid, "000000" if cod != "000000" else "111111", db=self.db), "Código incorrecto.")
        self.assertIsNone(auth.verificar_codigo(uid, cod, db=self.db))
        self.assertTrue(auth.email_verificado(uid, db=self.db))
        self.assertEqual(auth.verificar_codigo(uid, cod, db=self.db), "Pide un código nuevo.")   # single use

    def test_attempts_and_expiry(self):
        uid = self.reg(verificado=False)
        with mock.patch("core.mailer.enviar", return_value=True): auth.enviar_codigo(uid, db=self.db)
        for _ in range(auth.CODIGO_INTENTOS): auth.verificar_codigo(uid, "999999x", db=self.db)
        self.assertIn("caducado", auth.verificar_codigo(uid, "123456", db=self.db))

    def test_old_accounts_count_as_verified(self):
        uid = self.reg()
        c = sqlite3.connect(self.db); c.execute("UPDATE usuarios SET email_verificado=NULL"); c.commit(); c.close()
        self.assertTrue(auth.email_verificado(uid, db=self.db))


class DosPasos(Base):
    def test_totp_and_recovery(self):
        uid = self.reg()
        sec, uri = auth.totp_nuevo(uid, db=self.db)
        self.assertIn("otpauth://totp/Cuadrano:", uri); self.assertFalse(auth.totp_activo(uid, db=self.db))
        now = int(time.time() // 30)
        self.assertIsNone(auth.totp_activar(uid, "000000" if auth._totp(sec, now) != "000000" else "111111", db=self.db))
        codes = auth.totp_activar(uid, auth._totp(sec, now), db=self.db)
        self.assertEqual(len(codes), 8); self.assertTrue(auth.totp_activo(uid, db=self.db))
        self.assertFalse(auth.segundo_paso(uid, auth._totp(sec, now), db=self.db))          # same code can't be reused
        self.assertTrue(auth.segundo_paso(uid, auth._totp(sec, now + 1), db=self.db))       # next 30-s window is fine
        self.assertTrue(auth.segundo_paso(uid, codes[0], db=self.db))                        # recovery code works once
        self.assertFalse(auth.segundo_paso(uid, codes[0], db=self.db))
        self.assertEqual(auth.totp_desactivar(uid, "mala", codes[1], db=self.db), "La contraseña no es correcta.")
        self.assertIsNone(auth.totp_desactivar(uid, "clave-segura-2026", codes[1], db=self.db))
        self.assertFalse(auth.totp_activo(uid, db=self.db))

    def test_rfc6238_vector(self):
        import base64
        sec = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
        self.assertEqual(auth._totp(sec, 59 // 30), "287082")                                # RFC 6238 test vector (SHA1, T=59)


class PreferenciasYBorrado(Base):
    def test_prefs(self):
        uid = self.reg()
        self.assertEqual(auth.preferencias(uid, db=self.db), {"tema": "auto", "avisos_plazos": True, "resumen_semanal": False})
        auth.guardar_preferencias(uid, "dark", False, True, db=self.db)
        self.assertEqual(auth.preferencias(uid, db=self.db), {"tema": "dark", "avisos_plazos": False, "resumen_semanal": True})

    def test_delete_account_wipes_everything(self):
        uid = self.reg()
        c = sqlite3.connect(self.db); cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        c.execute("INSERT INTO facturas (hash, cliente_id, archivo, tipo) VALUES ('h1', ?, 'a.pdf', 'gasto')", (cid,)); c.commit(); c.close()
        tok = auth.crear_sesion(uid, db=self.db)
        with mock.patch("core.storage.borrar_prefijo") as borrar:
            self.assertEqual(auth.eliminar_cuenta(uid, "mala", db=self.db), "La contraseña no es correcta.")
            self.assertIsNone(auth.eliminar_cuenta(uid, "clave-segura-2026", db=self.db))
        self.assertEqual(borrar.call_count, 2)                                               # sync/<cid> and archivo/<cid>
        c = sqlite3.connect(self.db)
        self.assertEqual([c.execute(q, (x,)).fetchone()[0] for q, x in (("SELECT COUNT(*) FROM usuarios WHERE id=?", uid),
                          ("SELECT COUNT(*) FROM clientes WHERE id=?", cid), ("SELECT COUNT(*) FROM facturas WHERE cliente_id=?", cid))], [0, 0, 0])
        c.close()
        self.assertIsNone(auth.usuario_por_sesion(tok, db=self.db))

    def test_active_subscription_blocks_delete(self):
        uid = self.reg()
        c = sqlite3.connect(self.db); c.execute("UPDATE usuarios SET stripe_status='active' WHERE id=?", (uid,)); c.commit(); c.close()
        self.assertIn("suscripción activa", auth.eliminar_cuenta(uid, "clave-segura-2026", db=self.db))


if __name__ == "__main__":
    unittest.main()
