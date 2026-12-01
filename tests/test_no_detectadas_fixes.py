"""No detectadas: apuntar un descarte nunca rompe el escaneo, releer no apunta, el escaneo purga a los 30 dias y la lista trae date."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_fallo_drive import Base


class Fixes(Base):
    def test_el_escaneo_purga_no_detectadas_del_cliente(self):
        with mock.patch("core.no_detectadas.purgar") as p:
            self.correr()
        p.assert_called_with(self.cid)

    def test_si_purgar_falla_el_escaneo_sigue(self):
        with mock.patch("core.no_detectadas.purgar", side_effect=RuntimeError("bd")):
            r, logs = self.correr()
        self.assertEqual(r["procesados"], 5); self.assertIsNone(r["error"])

    def test_apuntar_fallido_no_cambia_el_resultado(self):
        import core.pipeline as P
        with mock.patch("core.no_detectadas.registrar_descartado", side_effect=RuntimeError("bd")):
            P._apuntar_descarte(True, self.cid, Path("drive_x.pdf"), "m", "repetida")   # no lanza

    def test_releer_no_apunta(self):
        import core.pipeline as P
        with mock.patch("core.no_detectadas.registrar_descartado") as r:
            P._apuntar_descarte(False, self.cid, Path("gmail_x_a.pdf"), "m", "duplicada")
            r.assert_not_called()
            P._apuntar_descarte(True, self.cid, Path("gmail_x_a.pdf"), "m", "duplicada")
            self.assertEqual(r.call_count, 1)

    def test_google_sync_no_se_rompe_si_apuntar_falla(self):
        from integrations import google_sync as G
        with mock.patch.object(G.no_detectadas, "registrar_descartado", side_effect=OSError("disco")):
            self.assertIsNone(G.registrar_descartado(self.cid, "drive", "a.pdf", "m", "plantilla"))

    def test_la_lista_trae_date(self):
        from core import no_detectadas as N
        N.registrar_descartado(self.cid, "drive", "a.pdf", "Es una plantilla sin rellenar.", "plantilla", drive_id="d1")
        try:
            it = N.listar(self.cid)[0]
            self.assertRegex(it["date"], r"^\d{4}-\d{2}-\d{2}$"); self.assertEqual(it["date"], it["createdAt"][:10])
        finally:
            for x in N.listar(self.cid): N.borrar(self.cid, x["id"])


if __name__ == "__main__":
    unittest.main()

