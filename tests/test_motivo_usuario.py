"""Motivo de revisión para el usuario: sin las notas internas del método y diciendo de quién es el NIF que falla (Factura 23
salió con «posición del NIF; NIF receptor no pasa checksum», 2026-10-23)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.motor import MOTIVO_DUP, motivo_usuario as m


class MotivoUsuario(unittest.TestCase):
    def test_nif_del_cliente_mal(self):
        t = m("posición del NIF; NIF receptor no pasa checksum", "ingreso", "08960243H", "B66392332")
        self.assertIn("NIF del cliente (B66392332) no es válido", t); self.assertNotIn("posición", t); self.assertNotIn("checksum", t)

    def test_quien_es_quien(self):
        self.assertIn("NIF del proveedor", m("NIF emisor no pasa checksum", "gasto", "B1", "X"))
        self.assertIn("NIF tuyo", m("NIF receptor no pasa checksum", "gasto", "B1", "X"))
        self.assertIn("NIF del emisor", m("NIF emisor no pasa checksum", "revisar"))

    def test_solo_notas_del_metodo(self):
        for x in ("posición del NIF", "bloque emisor/receptor", "proveedor conocido", "doble lectura 2/2", "corregido con el QR AEAT (total)"):
            self.assertEqual(m(x, "gasto"), "", x)

    def test_otros_motivos(self):
        self.assertEqual(m("sin número de factura", "revisar"), "Sin número de factura.")
        self.assertEqual(m(MOTIVO_DUP, "revisar"), "El emisor y el receptor tienen el mismo NIF.")
        self.assertEqual(m("", "gasto"), "")


if __name__ == "__main__":
    unittest.main()
