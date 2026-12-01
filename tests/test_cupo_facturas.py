import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres
import os, tempfile, unittest
from pathlib import Path
from unittest import mock
from core import pipeline as P
from core.ia_limites import LimiteIA


class TestCupoFacturas(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": os.path.join(self.d, "t.db")}); self.env.start()
        self.c = P.db()
        self.cid = self.c.execute("INSERT INTO clientes (nombre, nif, negocio) VALUES ('X','12345678Z','')").lastrowid; self.c.commit()

    def tearDown(self):
        self.c.close(); self.env.stop()

    def _plan(self, plan):
        return mock.patch("core.ia_limites._plan", return_value=plan)

    def test_uso_y_tope_pro(self):
        self.assertEqual(P.FACTURAS_MES["pro"], 1000)
        with self._plan("pro"), mock.patch.object(P, "_procesar", return_value="gasto"):
            self.assertEqual(P.uso_mensual(self.cid, self.c), {"usadas": 0, "limite": 1000, "pct": 0.0})
            for _ in range(3): P.procesar(Path("x.pdf"), self.c, self.cid, "N", "", "X")
            self.assertEqual(P.uso_mensual(self.cid, self.c)["usadas"], 3)
            self.c.execute("UPDATE facturas_uso SET n=800"); self.c.commit()
            self.assertEqual(P.uso_mensual(self.cid)["pct"], 80.0)
            self.c.execute("UPDATE facturas_uso SET n=1000"); self.c.commit()
            with self.assertRaises(LimiteIA) as e: P.procesar(Path("x.pdf"), self.c, self.cid, "N", "", "X")
            self.assertIn("1.000 facturas este mes", str(e.exception))

    def test_descartes_no_cuentan(self):
        with self._plan("pro"), mock.patch.object(P, "_procesar", return_value="repetida"):
            P.procesar(Path("x.pdf"), self.c, self.cid, "N", "", "X")
        self.assertEqual(P.uso_mensual(self.cid, self.c)["usadas"], 0)

    def test_ingest_file_devuelve_limite(self):
        f = Path(self.d) / "a.pdf"; f.write_bytes(b"%PDF-1 cupo")
        P._tabla_uso(self.c); self.c.execute("INSERT INTO facturas_uso VALUES (?,?,1000)", (self.cid, P._mes_madrid())); self.c.commit()
        with self._plan("pro"), mock.patch.object(P.storage, "guardar_fichero", return_value=str(f)):
            r = P.ingest_file(self.cid, f, con=self.c)
        self.assertEqual(r["estado"], "limite"); self.assertTrue(r["motivo"].startswith("Has llegado al l\u00edmite de 1.000"))


if __name__ == "__main__":
    unittest.main()
