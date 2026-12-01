"""Límites que no se reinician: el uso del mes (facturas, subidas, IA) cuenta por NIF/CIF y sigue tras borrar la cuenta o
cambiar el NIF; sin NIF no se lee nada (ni hay dirección de reenvío); solo gastan cupo ingresos, gastos y «por revisar»; y
releer una factura ni gasta ni se bloquea. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.pipeline as P
from core import auth, ia_limites, uso
from core.db import connect, init_db

NIF = "12345678Z"


class Base(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "u.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path, "INBOUND_EMAIL_SECRET": "x"}); self.env.start()
        self.con = init_db(connect(self.path))

    def tearDown(self):
        self.con.close(); self.env.stop()

    def cuenta(self, email="ana@gmail.com", nif=NIF):
        uid = auth.register(email, "contraseña123", nif, db=self.path) if nif else auth.register_sin_nif(email, "contraseña123", "Ana", db=self.path)
        return self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0], uid

    def gastar(self, cid, n):
        for _ in range(n): P._sumar_factura(self.con, cid)


class PorNif(Base):
    def test_deleting_the_account_does_not_reset_the_month(self):
        cid, uid = self.cuenta()
        self.gastar(cid, 10)   # plan Gratis: 10
        with self.assertRaises(P.LimiteFacturas): P.comprobar_cupo(self.con, cid)
        self.assertIsNone(auth.eliminar_cuenta(uid, "contraseña123", db=self.path))
        self.cuenta("otra@gmail.com", "87654321X")   # ocupa el id que SQLite reutilizaría: así la nueva es otra cuenta de verdad
        cid2, _ = self.cuenta()   # mismo NIF, cuenta nueva
        self.assertNotEqual(cid2, cid)
        self.assertEqual(P.uso_mensual(cid2, self.con)["usadas"], 10)
        with self.assertRaises(P.LimiteFacturas): P.comprobar_cupo(self.con, cid2)
        k = self.con.execute("SELECT clave FROM uso_mes").fetchone()[0]
        self.assertTrue(k.startswith("nif:")); self.assertNotIn(NIF, k)   # el NIF no se guarda en claro

    def test_changing_the_nif_carries_the_month_over(self):
        cid, _ = self.cuenta()
        self.gastar(cid, 7)
        from core.datos import update_client
        self.assertIsNone(update_client(cid, nombre="Ana", nif="87654321X", tipo="autonomo", negocio=""))
        self.assertEqual(int(uso.leer(self.con, cid, P._mes_madrid())["facturas"]), 7)

    def test_ai_budget_and_uploads_by_nif(self):
        cid, uid = self.cuenta()
        with mock.patch.object(ia_limites, "coste", return_value=1.5): ia_limites.registrar(cid, 1, 1)   # > 1 € del plan Gratis
        from core import subidas as upload
        upload._registrar(cid, 10)
        auth.eliminar_cuenta(uid, "contraseña123", db=self.path)
        self.cuenta("otra@gmail.com", "87654321X")
        cid2, _ = self.cuenta()
        self.assertNotEqual(cid2, cid)
        with self.assertRaises(ia_limites.LimiteIA): ia_limites.comprobar(cid2)
        self.assertEqual(upload._uso(cid2)[0], 10)
        self.assertEqual(upload.cupo(cid2, "free")[0], 0)


class SinNif(Base):
    def test_nothing_is_read_and_no_forwarding_address(self):
        cid, _ = self.cuenta(nif=None)
        f = Path(tempfile.mkdtemp()) / "f.pdf"; f.write_bytes(b"%PDF-1.4 x")
        with mock.patch.object(P, "_procesar") as proc:
            with self.assertRaises(P.LimiteFacturas) as e: P.procesar(f, self.con, cid)
        proc.assert_not_called(); self.assertIn("NIF/CIF", str(e.exception))
        self.assertEqual(P.ingest_file(cid, f, con=self.con)["estado"], "limite")
        self.assertIsNone(P.direccion_reenvio(cid))
        from core import inbound_email as E
        codigo = E.codigo_buzon(self.con, cid)
        r = E.procesar_email(b"From: a@b.c\nSubject: x\n\nhola", f"facturas+{codigo}@cuadrano.com", self.con)
        self.assertEqual((r["estado"], r["motivo"]), ("descartado", "cuenta sin NIF/CIF"))
        self.con.execute("UPDATE clientes SET nif=? WHERE id=?", (NIF, cid)); self.con.commit()
        self.assertTrue(P.direccion_reenvio(cid).startswith("facturas+"))


class QueCuenta(Base):
    def test_only_income_expense_and_review_count(self):
        cid, _ = self.cuenta()
        f = Path(tempfile.mkdtemp()) / "f.pdf"; f.write_bytes(b"%PDF-1.4 x")
        for tipo in ("no_factura", "descartar", "gasto", "revisar", "ingreso", "descartada"):
            with mock.patch.object(P, "_procesar", return_value=tipo): P.procesar(f, self.con, cid)
        self.assertEqual(P.uso_mensual(cid, self.con)["usadas"], 3)

    def test_rereading_neither_counts_nor_is_blocked(self):
        cid, _ = self.cuenta()
        self.gastar(cid, 10)
        f = Path(tempfile.mkdtemp()) / "f.pdf"; f.write_bytes(b"%PDF-1.4 x")
        with mock.patch.object(P, "_procesar", return_value="gasto"):
            self.assertEqual(P.procesar(f, self.con, cid, contar=False), "gasto")   # releer, con el cupo lleno
            with self.assertRaises(P.LimiteFacturas): P.procesar(f, self.con, cid)    # una nueva, no
        self.assertEqual(P.uso_mensual(cid, self.con)["usadas"], 10)
        import inspect
        self.assertIn("contar=False", inspect.getsource(P.releer))


if __name__ == "__main__":
    unittest.main()
