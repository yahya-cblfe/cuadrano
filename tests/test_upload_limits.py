"""Límites de subida: cupo mensual por plan, tope por hora y por lote; el lote se recorta a lo que cabe."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import subidas as U


class Limits(unittest.TestCase):
    def test_free_monthly_quota(self):
        with mock.patch.object(U, "_uso", return_value=(8, 0)):
            libres, usadas, lim, why = U.cupo(7, "free")
        self.assertEqual((libres, usadas, lim, why), (2, 8, 10, None))
        with mock.patch.object(U, "_uso", return_value=(10, 0)):
            libres, _, _, why = U.cupo(7, "free")
        self.assertEqual(libres, 0); self.assertIn("pasa a Pro", why)

    def test_hourly_and_batch_caps(self):
        with mock.patch.object(U, "_uso", return_value=(0, U.MAX_HORA)):
            self.assertIn("última hora", U.cupo(7, "pro")[3])
        with mock.patch.object(U, "_uso", return_value=(0, 0)):
            self.assertEqual(U.cupo(7, "pro")[0], U.MAX_LOTE)


class Nombres(unittest.TestCase):
    """Nombres y formatos de las subidas (antes en tests/test_upload.py, sobre ui/upload.py)."""
    def test_safe_name(self):
        for raw, ok in (("../../etc/passwd.pdf", "passwd.pdf"), ("C:\\x\\f.pdf", "f.pdf"), (".htaccess", "htaccess"), ("", "archivo"), ("a<b>.pdf", "a_b_.pdf")):
            self.assertEqual(U.safe_name(raw), ok, raw)

    def test_accepted(self):
        self.assertTrue(U.accepted("Factura.PDF", 10)); self.assertTrue(U.accepted("IMG_1.heic", 10))
        for n, size in (("x.exe", 10), ("x.pdf", 0), ("x.pdf", U.MAX_BYTES + 1), ("sin_extension", 10)):
            self.assertFalse(U.accepted(n, size), n)


if __name__ == "__main__":
    unittest.main()
