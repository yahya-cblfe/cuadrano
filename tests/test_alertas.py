"""Avisos al administrador por gasto de IA anormal (core.alertas): más de 1 €/día, 80 % del tope del mes y el tope de
llamadas por hora; como mucho uno al día por cuenta y tipo; el correo va a ALERTA_EMAIL. BD temporal, correo simulado."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import alertas, ia_limites
from core.db import connect, init_db


class Alertas(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "a.db"); init_db(connect(self.db)).close()
        e = mock.patch.dict(os.environ, {"FACTURAS_DB": self.db, "FACTURAS_TESTING": "1", "ALERTA_EMAIL": "admin@example.com"}); e.start(); self.addCleanup(e.stop)
        alertas._LISTAS.clear()
        from core import auth
        uid = auth.register("ana@example.com", "Clave-larga-de-prueba-9", "12345678Z", db=self.db); auth.set_plan(uid, "pro", db=self.db)
        c = connect(self.db); self.cid = c.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]; c.close()
        m = mock.patch("core.mailer.enviar", return_value=True); self.enviar = m.start(); self.addCleanup(m.stop)

    def gastar(self, euros):
        with mock.patch.object(ia_limites, "coste", return_value=euros):
            ia_limites.registrar(self.cid, 1000, 100)

    def asuntos(self):
        return [c.args[1] for c in self.enviar.call_args_list]

    def test_gasto_del_dia_avisa_una_vez(self):
        self.gastar(0.4); self.assertEqual(self.enviar.call_count, 0)
        self.gastar(0.7)   # 1,10 € hoy
        self.assertEqual(len([a for a in self.asuntos() if "hoy" in a]), 1)
        self.assertEqual(self.enviar.call_args.args[0], "admin@example.com")
        self.assertIn("ana@example.com", self.enviar.call_args.args[2])
        self.gastar(0.5); self.assertEqual(len([a for a in self.asuntos() if "hoy" in a]), 1)   # no se repite hoy

    def test_cerca_del_tope_del_mes(self):
        with mock.patch.object(alertas, "UMBRAL_DIA_EUR", 999):
            self.gastar(4.5); self.assertFalse(any("tope de IA" in a for a in self.asuntos()))
            self.gastar(0.4)   # 4,90 € de 6 € = 82 %
        self.assertTrue(any("tope de IA del mes" in a for a in self.asuntos()))

    def test_tope_por_hora(self):
        with mock.patch.dict(ia_limites.LLAMADAS_HORA, {"pro": 2}):
            for _ in range(2): ia_limites.registrar(self.cid, 10, 1)
            with self.assertRaises(ia_limites.LimiteIA): ia_limites.comprobar(self.cid)
            with self.assertRaises(ia_limites.LimiteIA): ia_limites.comprobar(self.cid)
        self.assertEqual(len([a for a in self.asuntos() if "por hora" in a]), 1)

    def test_presupuesto_pro(self):
        self.assertEqual(ia_limites.PRESUPUESTO_EUR["pro"], 6.00)


if __name__ == "__main__":
    unittest.main()
