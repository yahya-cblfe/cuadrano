"""Recurrentes: serie mensual con un mes vacío, trimestral, anual, importes y descartes."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
_os_env.environ["FACTURAS_TESTING"] = "1"
import os, sys, tempfile, unittest
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = ""
os.environ["FACTURAS_TESTING"] = "1"
import config
config.database_url = lambda: None
from core import db as cdb
from core.recurrentes import descartar, listar


def _abrir(path):
    os.environ["FACTURAS_DB"] = path
    return cdb.init_db(cdb.connect(path))


def _fact(c, cid, h, fecha, total, **kw):
    y, m = int(fecha[:4]), int(fecha[5:7])
    fila = dict(tipo="gasto", emisor_nombre="Iberdrola S.A.", emisor_nif="A12345674",
                receptor_nombre="Ana", receptor_nif="12345678Z", base=total, iva=0,
                cuadra=1, revisada=0, confianza=0.95)
    fila.update(kw)
    c.execute(
        "INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, fecha, anio, trimestre, "
        "emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, base, iva, total, cuadra, revisada, confianza) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (h, cid, h + ".pdf", "upload", fila["tipo"], fecha, y, (m - 1) // 3 + 1,
         fila["emisor_nombre"], fila["emisor_nif"], fila["receptor_nombre"], fila["receptor_nif"],
         fila["base"], fila["iva"], total, fila["cuadra"], fila["revisada"], fila["confianza"]))


class Recurrentes(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        self.c = _abrir(self.db)

    def tearDown(self):
        self.c.close()

    def _mensual_con_hueco(self, cid=1):
        # enero a julio de 2026 sin abril. La de mayo cubre el hueco: no se avisa abril.
        fechas = ["2026-01-15", "2026-02-15", "2026-03-15", "2026-05-15", "2026-06-15", "2026-07-15"]
        totales = [100, 102, 98, 101, 100, 99]
        for i, (f, t) in enumerate(zip(fechas, totales)):
            nombre = "Iberdrola S.A." if i < 4 else "IBERDROLA"
            nif = "A-12345674" if i % 2 == 0 else "ESA12345674"
            if i == 5:
                nif = "A12345675"  # mal leído, mismo nombre normalizado: se funde
                nombre = "IBERDROLA"
            _fact(self.c, cid, f"m{cid}{i}", f, t, emisor_nombre=nombre, emisor_nif=nif)

    def test_cuenta_vacia(self):
        self.assertEqual(listar(1, "2026-08-01"), [])

    def test_mensual_con_mes_vacio_no_avisa_el_hueco(self):
        self._mensual_con_hueco()
        self.c.commit()
        # 15 de junio + 11 días: gracia mensual 10. La última factura es el 15 de julio,
        # así que lo vencido es agosto, no el abril que falta.
        self.assertEqual(listar(1, "2026-06-26"), [])
        avisos = listar(1, "2026-08-26")
        self.assertEqual(len(avisos), 1)
        a = avisos[0]
        self.assertEqual(a["cadence"], "mensual")
        self.assertEqual(a["period"], "agosto 2026")
        self.assertNotIn("abril", a["period"])
        self.assertEqual(a["expectedDate"], "2026-08-15")
        self.assertEqual(a["lastDate"], "2026-07-15")
        self.assertEqual(a["nif"], "A12345674")
        self.assertFalse("nifValid" in a)
        self.assertEqual(a["key"], "gasto.nif-A12345674")
        self.assertEqual(a["name"], "Iberdrola S.A.")
        self.assertEqual(a["avgTotal"], 100)
        self.assertEqual(listar(1, "2026-08-25"), [])  # 10 días justos: todavía no

    def test_trimestral_y_anual(self):
        for i, f in enumerate(["2025-01-15", "2025-04-15", "2025-07-15", "2025-10-15"]):
            _fact(self.c, 1, f"t{i}", f, 300 + i, emisor_nombre="Seguros", emisor_nif="B12345674")
        for y in (2023, 2024, 2025):
            _fact(self.c, 1, f"y{y}", f"{y}-03-01", 80, tipo="ingreso",
                  emisor_nombre="Yo", emisor_nif="12345678Z",
                  receptor_nombre="Cliente Fijo", receptor_nif="B11111119")
        self.c.commit()
        self.assertEqual(listar(1, date(2026, 2, 4)), [])
        tri = listar(1, date(2026, 2, 5))
        self.assertEqual([a["cadence"] for a in tri], ["trimestral"])
        self.assertEqual(tri[0]["period"], "1T 2026")
        self.assertEqual(tri[0]["expectedDate"], "2026-01-15")
        # el 31 de marzo la anual cumple 30 días justos (no sale); la trimestral sigue vencida
        self.assertEqual([a["cadence"] for a in listar(1, "2026-03-31")], ["trimestral"])
        ambos = listar(1, "2026-04-01")
        self.assertEqual({(a["cadence"], a["period"], a["key"]) for a in ambos}, {
            ("trimestral", "1T 2026", "gasto.nif-B12345674"),
            ("anual", "2026", "ingreso.nif-B11111119"),
        })

    def test_importes_irregulares_y_fechas_sueltas(self):
        for i, f in enumerate(["2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15"]):
            _fact(self.c, 1, f"r{i}", f, 400 if i == 2 else 100, emisor_nombre="Varía", emisor_nif="B76543214")
        for i, f in enumerate(["2026-01-03", "2026-01-20", "2026-03-02", "2026-06-18"]):
            _fact(self.c, 1, f"d{i}", f, 50, emisor_nombre="Sueltos", emisor_nif="B00000018")
        for i, f in enumerate(["2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15"]):
            _fact(self.c, 1, f"b{i}", f, 140 if i == 3 else 100, emisor_nombre="Justo fuera", emisor_nif="B22222228")
        for i, (f, t) in enumerate(zip(["2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15"], [100, 110, 90, 105])):
            _fact(self.c, 1, f"k{i}", f, t, emisor_nombre="Dentro", emisor_nif="B36404291")
        self.c.commit()
        avisos = listar(1, "2026-06-01")
        self.assertEqual([a["name"] for a in avisos], ["Dentro"])
        self.assertEqual(avisos[0]["cadence"], "mensual")

    def test_no_confirmadas_no_cuentan(self):
        for i, f in enumerate(["2026-01-15", "2026-02-15", "2026-03-15", "2026-04-15"]):
            _fact(self.c, 1, f"n{i}", f, 40, emisor_nombre="Borrador", emisor_nif="B12345674", cuadra=0, revisada=0)
        self.c.commit()
        self.assertEqual(listar(1, "2026-06-01"), [])

    def test_descarte_y_aislamiento(self):
        self._mensual_con_hueco(1)
        self._mensual_con_hueco(2)
        self.c.commit()
        clave = "gasto.nif-A12345674"
        descartar(1, clave, "agosto 2026", "have_it")
        self.assertEqual(listar(1, "2026-08-26"), [])
        self.assertEqual(len(listar(2, "2026-08-26")), 1)  # la otra cuenta no se entera
        siguiente = listar(1, "2026-09-26")
        self.assertEqual(siguiente[0]["period"], "septiembre 2026")
        descartar(1, clave, "septiembre 2026", "ignore")
        accion = self.c.execute(
            'SELECT action FROM recordatorios_descartados WHERE cliente_id=1 AND "key"=? AND period=?',
            (clave, "agosto 2026")).fetchone()[0]
        self.assertEqual(accion, "have_it")
        self.assertEqual(listar(1, "2026-09-26"), [])
        self.assertEqual(len(listar(2, "2026-09-26")), 1)

    def test_none_this_period_solo_ese_periodo(self):
        self._mensual_con_hueco(1)
        self.c.commit()
        clave = "gasto.nif-A12345674"
        descartar(1, clave, "agosto 2026", "none_this_period")
        self.assertEqual(listar(1, "2026-08-26"), [])
        siguiente = listar(1, "2026-09-26")
        self.assertEqual(siguiente[0]["period"], "septiembre 2026")
        accion = self.c.execute(
            'SELECT action FROM recordatorios_descartados WHERE cliente_id=1 AND "key"=? AND period=?',
            (clave, "agosto 2026")).fetchone()[0]
        self.assertEqual(accion, "none_this_period")

    def test_tipo_de_descarte(self):
        with self.assertRaises(ValueError):
            descartar(1, "gasto.nif-A12345674", "agosto 2026", "borrar")


if __name__ == "__main__":
    unittest.main()
