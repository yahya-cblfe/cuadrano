"""NIF único (DNI, NIE, CIF), prueba de Pro de 14 días y escaneo semanal del plan Gratis por NIF, que no se reinician al
borrar la cuenta. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import auth, google_oauth, ia_limites, nif, uso
from core.db import connect, init_db

NIF = "12345678Z"


class Nif(unittest.TestCase):
    def test_tipos(self):
        for v in ("12345678Z", "X1234567L", "B12345674", "es-12.345.678 z", "ESB12345674"):
            self.assertTrue(nif.valido(v), v)
        for v in ("12345678A", "X1234567A", "B12345675", "", "HOLA"):
            self.assertFalse(nif.valido(v), v)

    def test_normaliza_y_misma_clave(self):
        self.assertEqual(nif.normalizar(" es-12.345.678-z "), "12345678Z")
        self.assertEqual(uso.clave_nif("ES 12345678-Z"), uso.clave_nif("12345678Z"))


class Base(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "u.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path}); self.env.start()
        self.con = init_db(connect(self.path))

    def tearDown(self):
        self.con.close(); self.env.stop()

    def cuenta(self, email="ana@gmail.com", n=NIF):
        uid = auth.register(email, "contraseña123", n, db=self.path)
        return self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0], uid


class Prueba(Base):
    def test_una_por_nif_aunque_se_borre_la_cuenta(self):
        cid, uid = self.cuenta()
        self.assertFalse(uso.prueba(self.con, cid)["used"])
        uso.empezar_prueba(self.con, cid)
        p = uso.prueba(self.con, cid)
        self.assertTrue(p["active"]); self.assertTrue(p["endsAt"].endswith("Z"))
        self.assertEqual(ia_limites._plan(self.con, cid), "pro")
        self.assertTrue(google_oauth.es_pro(self.con, cid))
        self.assertIsNone(auth.eliminar_cuenta(uid, "contraseña123", db=self.path))
        self.cuenta("otra@gmail.com", "X1234567L")
        cid2, _ = self.cuenta("ana2@gmail.com")
        uso.empezar_prueba(self.con, cid2)
        self.assertEqual(uso.prueba(self.con, cid2)["endsAt"], p["endsAt"])   # no vuelve a empezar

    def test_cuenta_gratis_de_antes_al_abrir_me(self):
        cid, uid = self.cuenta()   # con NIF y sin prueba (como las cuentas de antes)
        uso.empezar_prueba_si_toca(self.con, cid)
        self.assertTrue(uso.prueba(self.con, cid)["active"])

    def test_no_a_pro_ni_a_quien_paga_ni_dos_veces(self):
        cid, uid = self.cuenta()
        auth.set_plan(uid, "pro", db=self.path)
        uso.empezar_prueba_si_toca(self.con, cid)
        self.assertFalse(uso.prueba(self.con, cid)["used"])
        auth.set_plan(uid, "free", db=self.path)
        self.con.execute("UPDATE usuarios SET stripe_status='past_due' WHERE id=?", (uid,)); self.con.commit()
        uso.empezar_prueba_si_toca(self.con, cid)
        self.assertFalse(uso.prueba(self.con, cid)["used"])
        self.con.execute("UPDATE usuarios SET stripe_status='canceled' WHERE id=?", (uid,)); self.con.commit()
        uso.empezar_prueba(self.con, cid)
        self.con.execute("UPDATE pruebas_pro SET inicio=?", (time.time() - 30 * 86400,)); self.con.commit()
        uso.empezar_prueba_si_toca(self.con, cid)   # ya la usó: no vuelve a empezar
        self.assertFalse(uso.prueba(self.con, cid)["active"])

    def test_solo_al_poner_el_primer_nif(self):
        from unittest import mock
        import api.cuenta as A
        uid = auth.register_sin_nif("eva@gmail.com", "contraseña123", "Eva", db=self.path)
        cid = self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        auth.set_plan(uid, "pro", db=self.path)
        with mock.patch("core.datos.invalidate"): A._guardar_cliente(cid, {"nif": "X1234567L"})
        self.assertFalse(uso.prueba(self.con, cid)["used"])   # Pro: no hay prueba
        auth.set_plan(uid, "free", db=self.path)
        with mock.patch("core.datos.invalidate"): A._guardar_cliente(cid, {"nombre": "Eva SL"})
        self.assertFalse(uso.prueba(self.con, cid)["used"])   # guardar otros datos no la empieza

    def test_caducada(self):
        cid, _ = self.cuenta()
        uso.empezar_prueba(self.con, cid)
        self.con.execute("UPDATE pruebas_pro SET inicio=?", (time.time() - 15 * 86400,)); self.con.commit()
        self.assertFalse(uso.prueba(self.con, cid)["active"])
        self.assertEqual(ia_limites._plan(self.con, cid), "free")


class Escaneo(Base):
    def test_uno_por_semana_en_gratis_por_nif(self):
        cid, uid = self.cuenta()
        self.assertTrue(uso.gastar_escaneo(self.con, cid))
        self.assertFalse(uso.gastar_escaneo(self.con, cid))
        self.assertIsNone(auth.eliminar_cuenta(uid, "contraseña123", db=self.path))
        self.cuenta("otra@gmail.com", "X1234567L")
        cid2, _ = self.cuenta("ana2@gmail.com")
        self.assertFalse(uso.gastar_escaneo(self.con, cid2))

    def test_pro_sin_limite(self):
        cid, uid = self.cuenta()
        auth.set_plan(uid, "pro", db=self.path)
        for _ in range(3): self.assertTrue(uso.gastar_escaneo(self.con, cid))

    def test_programa_por_defecto(self):
        cid, _ = self.cuenta()
        self.assertEqual(google_oauth.programa(self.con, cid), (True, 7))


class Suscripcion(Base):
    def test_estado_local(self):
        from core import billing
        cid, uid = self.cuenta()
        self.assertIsNone(billing.estado(uid, db=self.path))
        c = billing._con(self.path)
        billing._upsert(c, "sub_1", uid, "cus_1", None, "pro", "active")
        billing._guardar_periodo("sub_1", "2026-11-22T10:00:00Z", False, c=c); c.close()
        self.assertEqual(billing.estado(uid, db=self.path), {"status": "active", "cancelAtPeriodEnd": False,
                                                            "renewsAt": "2026-11-22T10:00:00Z", "endsAt": None, "amountCents": None})
        billing._guardar_periodo("sub_1", None, True, db=self.path)
        e = billing.estado(uid, db=self.path)
        self.assertTrue(e["cancelAtPeriodEnd"]); self.assertEqual(e["endsAt"], "2026-11-22T10:00:00Z"); self.assertIsNone(e["renewsAt"])


if __name__ == "__main__":
    unittest.main()
