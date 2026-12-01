"""Orden por número de factura (natural): «9» antes que «10», «A-0001» antes que «A-0002», sin número al final."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import consultas
from core.db import connect, init_db


class OrdenNumero(unittest.TestCase):
    def setUp(self):
        self.c = init_db(connect(os.path.join(tempfile.mkdtemp(), "o.db")))
        self.c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana', '12345678Z')")
        for i, n in enumerate(["10", "9", "", "2", "11", None]):
            self.c.execute("INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, numero, total, cuadra, revisada, confianza, fecha) "
                           "VALUES (?,1,'f.pdf','drive','ingreso',?,1,1,1,1,'2026-09-01')", (f"h{i}", n))
        self.c.commit()
        self.addCleanup(self.c.close)

    def numeros(self, sort):
        df, _ = consultas.pagina(self.c, 1, sort=sort, limit=50, offset=0)
        return ["" if x is None or x != x else str(x) for x in df["numero"]]   # NaN de pandas = sin número

    def test_ascendente_y_descendente(self):
        self.assertEqual(self.numeros("number_asc")[:4], ["2", "9", "10", "11"])
        self.assertEqual(self.numeros("number_desc")[:4], ["11", "10", "9", "2"])
        self.assertEqual(sorted(self.numeros("number_asc")[4:]), ["", ""])   # sin número, al final


if __name__ == "__main__":
    unittest.main()
