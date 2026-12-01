"""Migraciones al arrancar con una tabla ocupada por otra conexión (Postgres, lock_timeout): se reintenta en vez de
quedarse esperando sin fin; otro error no se reintenta."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db as D, esquema


class Ocupada(Exception):
    sqlstate = "55P03"


class Cerrojo(unittest.TestCase):
    def setUp(self):
        antes = esquema.LISTO
        self.addCleanup(setattr, esquema, "LISTO", antes)   # preparar() lo pone a True: no debe quedarse para los demás tests

    def test_reintenta_si_la_tabla_esta_ocupada(self):
        llamadas = []
        def preparar(ruta):
            llamadas.append(ruta)
            if len(llamadas) < 3: raise Ocupada("canceling statement due to lock timeout")
        with mock.patch.object(esquema, "_preparar", side_effect=preparar), mock.patch("time.sleep"):
            esquema.preparar("x.db")
        self.assertEqual(len(llamadas), 3); self.assertTrue(esquema.LISTO)

    def test_otro_error_no_se_reintenta(self):
        with mock.patch.object(esquema, "_preparar", side_effect=ValueError("otra cosa")) as p, mock.patch("time.sleep"):
            with self.assertRaises(ValueError): esquema.preparar("x.db")
        self.assertEqual(p.call_count, 1)

    def test_deteccion(self):
        self.assertTrue(D.cerrojo_ocupado(Ocupada("x"))); self.assertTrue(D.cerrojo_ocupado(RuntimeError("canceling statement due to lock timeout")))
        self.assertFalse(D.cerrojo_ocupado(RuntimeError("syntax error")))


if __name__ == "__main__":
    unittest.main()
