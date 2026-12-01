"""core.esquema: el esquema se crea al arrancar (una vez) y después las funciones de uso/pruebas/suscripciones no
ejecutan DDL durante las peticiones. BD temporal SQLite, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import auth, billing, esquema, uso
from core.db import connect


class Esquema(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "e.db")
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path}); self.env.start()

    def tearDown(self):
        esquema.LISTO = False; self.env.stop()

    def test_arranque_crea_todo_y_luego_no_hay_ddl(self):
        esquema.preparar(self.path)
        self.assertTrue(esquema.LISTO)
        c = connect(self.path)
        tablas = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"clientes", "facturas", "usuarios", "subscriptions", "uso_mes", "pruebas_pro", "facturas_uso", "plazas_google"} <= tablas)
        self.assertIn("escaneos", {r[1] for r in c.execute("PRAGMA table_info(uso_mes)")})
        self.assertIn("current_period_end", {r[1] for r in c.execute("PRAGMA table_info(subscriptions)")})
        sentencias = []
        c.set_trace_callback(sentencias.append)
        uid = auth.register("ana@gmail.com", "contraseña123", "12345678Z", db=self.path)
        cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        uso.empezar_prueba(c, cid); uso.prueba(c, cid); uso.gastar_escaneo(c, cid)
        billing.estado(uid, db=self.path)
        ddl = [s for s in sentencias if s.lstrip().upper().startswith(("CREATE", "ALTER"))]
        self.assertEqual(ddl, []); c.close()

    def test_lifespan_de_la_api(self):
        with mock.patch.object(esquema, "preparar") as p:
            import asyncio
            from api.main import _arranque
            async def correr():
                async with _arranque(None): pass
            asyncio.run(correr())
            p.assert_called_once()


if __name__ == "__main__":
    unittest.main()
