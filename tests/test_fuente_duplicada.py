"""Misma cuenta en Google y en IMAP: Fuentes avisa de que se descarga dos veces. No cambia el escaneo ni borra nada.
El hash del fichero ya se salta la copia. BD temporal, sin red."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from api.fuentes import AVISO_DOBLE, _buzon
from test_api import Base


class Duplicada(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]

    def google(self, email):
        self.sql("INSERT INTO google_tokens (cliente_id, token_enc, email, updated_at) VALUES (?,?,?,?)",
                 (self.cid, "x", email, "2026-10-01T00:00:00+00:00"))

    def imap(self, correo, estado="conectado"):
        self.sql("""INSERT INTO imap_cuentas (cliente_id, correo, host, puerto, clave_enc, estado, fallos, desde, updated_at, tipo)
                    VALUES (?,?,?,993,'x',?,0,'2026-01-01','2026-10-01','imap')""",
                 (self.cid, correo, "imap.gmail.com", estado))

    def fuentes(self):
        return {s["id"]: s for s in self.c.get("/v1/sources").json()}

    def test_mismo_gmail_avisa_y_no_toca_nada(self):
        self.google("Ana.Perez+facturas@gmail.com"); self.imap("anaperez@googlemail.com")
        antes = (self.sql("SELECT COUNT(*) FROM google_tokens")[0][0], self.sql("SELECT COUNT(*) FROM imap_cuentas")[0][0])
        f = self.fuentes()
        self.assertEqual(f["google"]["warning"], AVISO_DOBLE)
        self.assertEqual(f["imap"]["warning"], AVISO_DOBLE)
        self.assertIn("se descarga dos veces", AVISO_DOBLE)
        self.assertNotIn("warning", f["reenvio"]); self.assertNotIn("warning", f["telegram"]); self.assertNotIn("warning", f["subida"])
        self.assertEqual(antes, (self.sql("SELECT COUNT(*) FROM google_tokens")[0][0], self.sql("SELECT COUNT(*) FROM imap_cuentas")[0][0]))
        self.assertTrue(f["google"]["detail"])
        self.assertNotIn("se descarga dos veces", f["google"]["detail"])   # el aviso no sustituye al detalle del escaneo

    def test_otra_cuenta_o_sin_correo_no_avisa(self):
        self.google("ana@gmail.com"); self.imap("otro@gmail.com")
        f = self.fuentes()
        self.assertNotIn("warning", f["google"]); self.assertNotIn("warning", f["imap"])
        self.sql("UPDATE google_tokens SET email=NULL")
        f = self.fuentes()
        self.assertEqual(f["google"]["label"], "Gmail y Drive")
        self.assertNotIn("warning", f["google"]); self.assertNotIn("warning", f["imap"])

    def test_solo_una_fuente_no_avisa(self):
        self.imap("ana@gmail.com")
        self.assertNotIn("warning", self.fuentes()["imap"])
        self.sql("DELETE FROM imap_cuentas"); self.google("ana@gmail.com")
        self.assertNotIn("warning", self.fuentes()["google"])

    def test_buzon_gmail(self):
        self.assertEqual(_buzon(" Ana.Perez+x@GoogleMail.com "), _buzon("anaperez@gmail.com"))
        self.assertNotEqual(_buzon("ana@empresa.com"), _buzon("a.na@empresa.com"))
        self.assertEqual(_buzon(""), "")


if __name__ == "__main__":
    unittest.main()
