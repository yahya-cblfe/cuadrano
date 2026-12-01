"""Plan Gratis: el correo IMAP se lee como mucho una vez por semana en total (pasada de cada hora + «Escanear ahora»)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import os, sys, unittest
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base as _ApiBase
from core.db import connect
from core import imap_sync, uso


class GratisSemanal(_ApiBase):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        self.sql("INSERT INTO imap_cuentas (cliente_id, correo, host, puerto, clave_enc, estado, fallos, desde, tipo) "
                 "VALUES (?, 'ana@gmail.com', 'imap.gmail.com', 993, 'x', 'conectado', 0, '2026-01-01', 'imap')", (self.cid,))

    def toca(self):
        c = connect(self.path)
        try: return imap_sync.toca_auto(c, self.cid)
        finally: c.close()

    def ultima(self, dias):
        self.sql("UPDATE imap_cuentas SET ultima=?", ((datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds"),))

    def test_pro_y_prueba_cada_hora(self):
        self.ultima(0)
        self.assertTrue(self.toca()); self.assertTrue(self.toca())   # prueba de 14 días: como Pro
        self.sql("UPDATE pruebas_pro SET inicio=0"); self.sql("UPDATE usuarios SET plan='pro' WHERE id=?", (self.u["id"],))
        self.assertTrue(self.toca())

    def test_gratis_una_vez_por_semana(self):
        self.sql("UPDATE pruebas_pro SET inicio=0")
        self.ultima(2); self.assertFalse(self.toca())                 # leído hace 2 días: espera
        self.ultima(8); self.assertTrue(self.toca())                  # 7 días o más: toca, y gasta el de la semana
        self.assertFalse(self.toca())                                 # la siguiente pasada de la semana ya no
        c = connect(self.path)
        try: self.assertFalse(uso.gastar_escaneo(c, self.cid))       # ni «Escanear ahora»
        finally: c.close()

    def test_gratis_tras_escanear_ahora_no_hay_automatico(self):
        self.sql("UPDATE pruebas_pro SET inicio=0"); self.ultima(30)
        c = connect(self.path)
        try: self.assertTrue(uso.gastar_escaneo(c, self.cid))
        finally: c.close()
        self.assertFalse(self.toca())


if __name__ == "__main__":
    unittest.main()
