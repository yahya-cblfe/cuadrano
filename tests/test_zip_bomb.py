"""xlsx/docx/ods/odt son ZIP: se mira el índice antes de abrirlos y una zip bomb se descarta sin descomprimirla."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import formatos


class ZipBomb(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def bomba(self, nombre, mb=150):
        p = self.d / nombre
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            with z.open("word/document.xml", "w", force_zip64=True) as f:
                bloque = b"\0" * (1024 * 1024)
                for _ in range(mb): f.write(bloque)
        return p

    def test_bombs_are_refused_before_parsing(self):
        for n in ("a.docx", "a.xlsx", "a.odt", "a.ods"):
            p = self.bomba(n)
            self.assertLess(p.stat().st_size, 2_000_000)
            with mock.patch("docx.Document", side_effect=AssertionError("no debe abrirse")), \
                 mock.patch("openpyxl.load_workbook", side_effect=AssertionError("no debe abrirse")):
                with self.assertRaises(formatos.ZipPeligroso): formatos.a_texto(p)

    def test_high_ratio_entry_is_refused(self):
        with self.assertRaises(formatos.ZipPeligroso): formatos.comprobar_zip(self.bomba("r.docx", mb=20))

    def test_many_entries_and_bad_zip(self):
        p = self.d / "m.xlsx"
        with zipfile.ZipFile(p, "w") as z:
            for i in range(formatos.MAX_ZIP_ENTRADAS + 1): z.writestr(f"x/{i}.xml", b"")
        with self.assertRaises(formatos.ZipPeligroso): formatos.comprobar_zip(p)
        (self.d / "roto.docx").write_bytes(b"no soy un zip")
        with self.assertRaises(formatos.ZipPeligroso): formatos.comprobar_zip(self.d / "roto.docx")

    def test_normal_documents_still_work(self):
        import docx, openpyxl
        d = docx.Document(); d.add_paragraph("Factura F-1 total 121,00"); d.save(self.d / "ok.docx")
        self.assertIn("F-1", formatos.a_texto(self.d / "ok.docx"))
        wb = openpyxl.Workbook(); wb.active["A1"] = "Base"; wb.active["B1"] = 100; wb.save(self.d / "ok.xlsx")
        self.assertIn("Base | 100", formatos.a_texto(self.d / "ok.xlsx"))

    def test_motor_discards_bomb(self):
        from core import motor
        d, text = motor.leer(self.bomba("f.docx"), "12345678Z")
        self.assertEqual((d, text), ({"error": "descartada"}, ""))


class EntradasNuevas(unittest.TestCase):
    """Caminos que abren un xlsx y llegaron a main después del parche: la detección de plantillas (pipeline, antes de
    a_texto), el pipeline entero (se descarta con su motivo, sin abrirlo)."""
    setUp, bomba = ZipBomb.setUp, ZipBomb.bomba

    def test_plantillas_no_abre_una_bomba(self):
        p = self.bomba("hoja.xlsx")
        with mock.patch("openpyxl.load_workbook", side_effect=AssertionError("no debe abrirse")):
            with self.assertRaises(formatos.ZipPeligroso): formatos.solo_plantillas(p)


    def test_bytes_normales_pasan(self):
        import io, openpyxl
        wb = openpyxl.Workbook(); wb.active["A1"] = "Fecha"; buf = io.BytesIO(); wb.save(buf)
        formatos.comprobar_zip(buf.getvalue())   # sin excepción

    def test_el_pipeline_la_descarta_con_su_motivo(self):
        from core import pipeline
        from core.db import connect, init_db
        con = init_db(connect(str(self.d / "t.db")))
        p = self.bomba("upload_abcd1234_factura.xlsx")
        with mock.patch("openpyxl.load_workbook", side_effect=AssertionError("no debe abrirse")), \
             mock.patch.object(pipeline, "leer", side_effect=AssertionError("no debe llegar a la IA")):
            r = pipeline._procesar(p, con, 1, nif="12345678Z", negocio="", nombre="Ana", anotar=False)
        self.assertEqual(r, "descartada")
        self.assertEqual(pipeline.ULTIMO.codigo, "documento_danado")
        con.close()


if __name__ == "__main__":
    unittest.main()
