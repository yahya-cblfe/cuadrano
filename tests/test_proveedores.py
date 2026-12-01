"""Terceros: dos grafías de un NIF, NIF mal leído, filtros, confirmadas y otra cuenta."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
_os_env.environ["FACTURAS_TESTING"] = "1"
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = ""
os.environ["FACTURAS_TESTING"] = "1"
import config
config.database_url = lambda: None
from core import db as cdb
from core.proveedores import listar, normalizar_nombre


def _abrir(path):
    os.environ["FACTURAS_DB"] = path
    return cdb.init_db(cdb.connect(path))


def _fact(c, cid, h, **kw):
    fila = dict(archivo=h + ".pdf", origen="upload", tipo="gasto", fecha="2026-01-15",
                anio=2026, trimestre=1, emisor_nombre="Acme SL", emisor_nif="B12345674",
                receptor_nombre="Ana", receptor_nif="12345678Z", base=100, iva=21, total=121,
                cuadra=1, revisada=0, confianza=0.95)
    fila.update(kw)
    c.execute(
        "INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, fecha, anio, trimestre, "
        "emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, base, iva, total, cuadra, revisada, confianza) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (h, cid, fila["archivo"], fila["origen"], fila["tipo"], fila["fecha"], fila["anio"], fila["trimestre"],
         fila["emisor_nombre"], fila["emisor_nif"], fila["receptor_nombre"], fila["receptor_nif"],
         fila["base"], fila["iva"], fila["total"], fila["cuadra"], fila["revisada"], fila["confianza"]))


class Nombres(unittest.TestCase):
    def test_formas_sociales_acentos_y_puntuacion(self):
        self.assertEqual(normalizar_nombre("Acme, S.L.U."), "acme")
        self.assertEqual(normalizar_nombre("ACME S.L."), "acme")
        self.assertEqual(normalizar_nombre("Acme S.A."), "acme")
        self.assertEqual(normalizar_nombre("Café & Té S.L."), "cafe te")
        self.assertEqual(normalizar_nombre("Salamanca"), "salamanca")
        self.assertEqual(normalizar_nombre("Isla SL"), "isla")
        self.assertEqual(normalizar_nombre("Santa Ana"), "santa ana")


class Proveedores(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        self.c = _abrir(self.db)

    def tearDown(self):
        self.c.close()

    def test_cuenta_vacia(self):
        self.assertEqual(listar(1, "gasto"), [])
        self.assertEqual(listar(1, "ingreso"), [])

    def test_dos_grafias_de_un_nif(self):
        _fact(self.c, 1, "a1", emisor_nombre="Iberdrola S.A.", emisor_nif="A-12345674", total=100, base=80, iva=20, fecha="2026-01-10")
        _fact(self.c, 1, "a2", emisor_nombre="Iberdrola S.A.", emisor_nif="ESA12345674", total=50, base=40, iva=10, fecha="2026-02-10")
        _fact(self.c, 1, "a3", emisor_nombre="IBERDROLA", emisor_nif="es.a.12345674", total=25, base=20, iva=5, fecha="2026-03-10")
        _fact(self.c, 1, "b1", emisor_nombre="Talleres Norte", emisor_nif="B11111119", total=10, base=10, iva=0, fecha="2026-03-01")
        self.c.commit()
        rows = listar(1, "gasto")
        self.assertEqual([r["nif"] for r in rows], ["A12345674", "B11111119"])
        acme = rows[0]
        self.assertEqual(acme["name"], "Iberdrola S.A.")
        self.assertEqual(acme["count"], 3)
        self.assertEqual(acme["total"], 175)
        self.assertEqual(acme["lastDate"], "2026-03-10")
        self.assertTrue(acme["nifValid"])
        self.assertEqual(acme["key"], "gasto.nif-A12345674")
        self.assertGreater(rows[0]["total"], rows[1]["total"])

    def test_empate_de_grafia_se_queda_la_mas_reciente(self):
        _fact(self.c, 1, "a", emisor_nombre="Acme S.L.", emisor_nif="B12345674", fecha="2026-01-01", total=10)
        _fact(self.c, 1, "b", emisor_nombre="ACME SL", emisor_nif="B12345674", fecha="2026-06-01", total=10)
        self.c.commit()
        self.assertEqual(listar(1, "gasto")[0]["name"], "ACME SL")

    def test_nif_mal_leido_se_funde_y_marca_nif_invalid(self):
        _fact(self.c, 1, "a", emisor_nombre="Acme S.L.", emisor_nif="B12345674", total=100, fecha="2026-01-02")
        _fact(self.c, 1, "b", emisor_nombre="Acme S.L.", emisor_nif="B-12345674", total=40, fecha="2026-02-02")
        _fact(self.c, 1, "c", emisor_nombre="ACME SL", emisor_nif="B12345675", total=10, fecha="2026-03-02")
        _fact(self.c, 1, "d", emisor_nombre="Otra Cosa", emisor_nif="B12345675", total=7, fecha="2026-03-03")
        self.c.commit()
        rows = {r["name"]: r for r in listar(1, "gasto")}
        self.assertEqual(rows["Acme S.L."]["nif"], "B12345674")
        self.assertFalse(rows["Acme S.L."]["nifValid"])
        self.assertEqual(rows["Acme S.L."]["count"], 3)
        self.assertEqual(rows["Acme S.L."]["total"], 150)
        self.assertEqual(rows["Acme S.L."]["key"], "gasto.nif-B12345674")
        self.assertEqual(rows["Otra Cosa"]["nif"], "B12345675")
        self.assertFalse(rows["Otra Cosa"]["nifValid"])
        self.assertEqual(rows["Otra Cosa"]["count"], 1)
        self.assertEqual(rows["Otra Cosa"]["key"], "gasto.nom-otra-cosa")

    def test_sin_nif_no_se_funde_aunque_el_nombre_coincida(self):
        _fact(self.c, 1, "a", emisor_nombre="Café Luna S.L.", emisor_nif="B12345674", total=40, fecha="2026-01-02")
        _fact(self.c, 1, "b", emisor_nombre="cafe luna", emisor_nif="", total=60, fecha="2026-04-02")
        _fact(self.c, 1, "c", emisor_nombre="Otro Bar", emisor_nif=None, total=5, fecha="2026-04-03")
        self.c.commit()
        rows = listar(1, "gasto")
        self.assertEqual([(r["name"], r["nif"], r["nifValid"], r["count"], r["total"]) for r in rows], [
            ("cafe luna", None, False, 1, 60),
            ("Café Luna S.L.", "B12345674", True, 1, 40),
            ("Otro Bar", None, False, 1, 5),
        ])

    def test_ingreso_usa_el_receptor_y_filtra_fechas_y_busqueda(self):
        _fact(self.c, 1, "i1", tipo="ingreso", receptor_nombre="Cliente Uno", receptor_nif="B11111119",
              emisor_nombre="Yo", emisor_nif="12345678Z", total=200, fecha="2026-02-01")
        _fact(self.c, 1, "i2", tipo="ingreso", receptor_nombre="Cliente Uno S.L.", receptor_nif="B11111119",
              total=50, fecha="2026-05-01")
        _fact(self.c, 1, "g1", tipo="gasto", emisor_nombre="Proveedor", emisor_nif="A12345674", total=999, fecha="2026-02-01")
        _fact(self.c, 2, "x", tipo="ingreso", receptor_nombre="Ajeno", receptor_nif="B22222228", total=800, fecha="2026-02-01")
        self.c.commit()
        self.assertEqual(listar(1, "gasto")[0]["name"], "Proveedor")
        self.assertEqual(listar(1, "ingreso", desde="2026-01-01", hasta="2026-03-31")[0]["total"], 200)
        self.assertEqual(listar(1, "ingreso")[0]["count"], 2)
        self.assertEqual(listar(1, "ingreso", q="uno")[0]["nif"], "B11111119")
        self.assertEqual(listar(1, "ingreso", q="no-esta"), [])
        self.assertEqual(listar(2, "ingreso")[0]["name"], "Ajeno")
        self.assertEqual(listar(1, "ingreso"), listar(1, "ingreso"))
        self.assertNotIn("Ajeno", [r["name"] for r in listar(1, "ingreso")])
        self.assertEqual(listar(9, "ingreso"), [])

    def test_solo_confirmadas(self):
        _fact(self.c, 1, "ok", emisor_nombre="Buena", emisor_nif="B12345674", total=30)
        _fact(self.c, 1, "rev", emisor_nombre="Revisada", emisor_nif="A12345674", total=20, cuadra=0, revisada=1, confianza=0.2)
        _fact(self.c, 1, "baja", emisor_nombre="Dudosa", emisor_nif="B11111119", total=999, cuadra=1, confianza=0.5)
        _fact(self.c, 1, "pct", emisor_nombre="Porcentaje", emisor_nif="B76543214", total=999, cuadra=1, confianza=50)
        _fact(self.c, 1, "alta", emisor_nombre="Segura", emisor_nif="B00000018", total=8, cuadra=1, confianza=95)
        _fact(self.c, 1, "cuad", emisor_nombre="No cuadra", emisor_nif="B22222228", total=999, cuadra=0, revisada=0)
        _fact(self.c, 1, "dup", tipo="duplicada", emisor_nombre="Copia", emisor_nif="B12345674", total=999)
        _fact(self.c, 1, "no", tipo="no_factura", emisor_nombre="Presupuesto", total=999)
        _fact(self.c, 1, "des", tipo="descartar", emisor_nombre="Ticket", total=999)
        _fact(self.c, 1, "por", tipo="revisar", emisor_nombre="Pendiente", total=999, cuadra=1, revisada=1)
        self.c.commit()
        nombres = {r["name"] for r in listar(1, "gasto")}
        self.assertEqual(nombres, {"Buena", "Revisada", "Segura"})

    def test_tipo_invalido(self):
        with self.assertRaises(ValueError):
            listar(1, "revisar")


if __name__ == "__main__":
    unittest.main()
