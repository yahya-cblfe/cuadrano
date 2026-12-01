"""Confirmar solo marca la factura y devuelve JSON (nunca un fichero ni una redirección); el original se abre en el
navegador: un PDF no lleva 'Content-Security-Policy: sandbox' (Chrome lo descarga en vez de mostrarlo). BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base
from core import storage


class ConfirmarYFichero(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        self.id = self.factura(self.cid, archivo="drive_ab12cd34_hoja.pdf", origen="drive")

    def test_confirmar_devuelve_json_sin_descarga(self):
        storage.guardar(f"sync/{self.cid}/drive_ab12cd34_hoja.pdf", b"%PDF-1.4 x")
        r = self.c.post(f"/v1/invoices/{self.id}/confirm", json={}, follow_redirects=False)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("application/json"))
        self.assertNotIn("content-disposition", r.headers); self.assertNotIn("location", r.headers)
        self.assertEqual(r.json()["status"], "confirmada")

    def test_pdf_se_abre_en_el_navegador(self):
        storage.guardar(f"sync/{self.cid}/drive_ab12cd34_hoja.pdf", b"%PDF-1.4 x")
        r = self.c.get(f"/v1/invoices/{self.id}/file")
        self.assertEqual(r.headers["content-type"], "application/pdf")
        self.assertTrue(r.headers["content-disposition"].startswith("inline"))
        self.assertNotIn("content-security-policy", r.headers)

    def test_otros_tipos_siguen_con_sandbox(self):
        self.sql("UPDATE facturas SET archivo='f.png' WHERE rowid=?", (self.id,))
        storage.guardar(f"sync/{self.cid}/f.png", b"\x89PNG")
        r = self.c.get(f"/v1/invoices/{self.id}/file")
        self.assertEqual(r.headers["content-security-policy"], "sandbox")


if __name__ == "__main__":
    unittest.main()
