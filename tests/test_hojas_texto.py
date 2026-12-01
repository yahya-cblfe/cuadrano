"""Texto de hojas de cálculo para la IA y el filtro del NIF: encabezado/pie de página y cuadros de texto (donde las plantillas
de Excel ponen los datos del emisor), NIF guardado como número con ceros a la izquierda y fechas como se ven en la hoja.
Sin esto, facturas propias en xlsx salían como «no es tuya» (2026-10-23)."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import datetime, os, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import openpyxl
from core import formatos, prefiltro

NIF = "08960243H"

DRAWING = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
           'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><xdr:twoCellAnchor>'
           '<xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
           '<xdr:to><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>3</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
           '<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="2" name="Cuadro 1"/><xdr:cNvSpPr txBox="1"/></xdr:nvSpPr><xdr:spPr/>'
           '<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>Emisor Prueba</a:t></a:r></a:p><a:p><a:r><a:t>NIF </a:t></a:r>'
           '<a:r><a:t>08960243H</a:t></a:r></a:p></xdr:txBody></xdr:sp><xdr:clientData/></xdr:twoCellAnchor></xdr:wsDr>')


def con_cuadro_de_texto(ruta: Path) -> None:
    """Añade a la primera hoja un cuadro de texto (openpyxl no los escribe): drawing + relación + tipo de contenido."""
    tmp = ruta.with_suffix(".tmp")
    with zipfile.ZipFile(ruta) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for it in src.infolist():
            data = src.read(it.filename)
            if it.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</worksheet>", b'<drawing r:id="rIdD1"/></worksheet>')
                if b'xmlns:r=' not in data:
                    data = data.replace(b"<worksheet ", b'<worksheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ', 1)
            if it.filename == "[Content_Types].xml":
                data = data.replace(b"</Types>", b'<Override PartName="/xl/drawings/drawing1.xml" '
                                    b'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>')
            dst.writestr(it, data)
        dst.writestr("xl/drawings/drawing1.xml", DRAWING)
        dst.writestr("xl/worksheets/_rels/sheet1.xml.rels",
                     '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
                     'Target="../drawings/drawing1.xml"/></Relationships>')
    tmp.replace(ruta)


class TextoHojas(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.dir, True)

    def hoja(self, nombre="f.xlsx", cabecera=None, pie=None):
        wb = openpyxl.Workbook(); ws = wb.active
        if cabecera: ws.oddHeader.center.text = cabecera
        if pie: ws.oddFooter.left.text = pie
        ws["A1"] = "FACTURA 32"; ws["A2"] = "Cliente"; ws["B2"] = "Cliente Ejemplo SL"
        ws["A3"] = "Fecha"; ws["B3"] = datetime.datetime(2026, 9, 1); ws["B3"].number_format = "dd/mm/yyyy"
        ws["A4"] = "Total"; ws["B4"] = 580.8
        p = self.dir / nombre; wb.save(p); return p

    def test_nif_en_el_encabezado(self):
        p = self.hoja(cabecera="EMISOR PRUEBA\nNIF 08960243H &P")
        t = formatos.a_texto(p)
        self.assertIn("08960243H", t); self.assertNotIn("_x000a_", t); self.assertNotIn("&P", t)
        self.assertTrue(prefiltro.lleva_nif(t, NIF))

    def test_nif_en_el_pie(self):
        self.assertTrue(prefiltro.lleva_nif(formatos.a_texto(self.hoja(pie="NIF: 08960243-H")), NIF))

    def test_nif_en_un_cuadro_de_texto(self):
        p = self.hoja(); con_cuadro_de_texto(p)
        t = formatos.a_texto(p)
        self.assertIn("NIF 08960243H", t); self.assertIn("FACTURA 32", t)

    def test_sin_nif_sigue_sin_nif(self):
        self.assertFalse(prefiltro.lleva_nif(formatos.a_texto(self.hoja()), NIF))

    def test_numero_con_ceros_y_fecha(self):
        wb = openpyxl.Workbook(); ws = wb.active
        ws["A1"] = "NIF"; ws["B1"] = 2391208; ws["B1"].number_format = "00000000"; ws["C1"] = "J"
        ws["A2"] = "Fecha"; ws["B2"] = datetime.datetime(2026, 9, 1); ws["B2"].number_format = "dd/mm/yyyy"
        ws["A3"] = "Base"; ws["B3"] = 480.0; ws["A4"] = "IVA"; ws["B4"] = 100.80000000000001
        p = self.dir / "n.xlsx"; wb.save(p)
        t = formatos.a_texto(p)
        self.assertIn("02391208 | J", t); self.assertIn("01/09/2026", t); self.assertNotIn("00:00:00", t)
        self.assertIn("Base | 480", t); self.assertIn("IVA | 100.8", t); self.assertNotIn("100.80000000000001", t)

    def test_valor(self):
        v = formatos._valor
        self.assertEqual(v(7, "000"), "007"); self.assertEqual(v(7.0, "General"), "7"); self.assertEqual(v(1.5), "1.5")
        self.assertEqual(v(datetime.date(2026, 1, 2)), "02/01/2026"); self.assertEqual(v("x"), "x"); self.assertIs(v(True), True)

    def test_hoja_rota_no_rompe(self):
        p = self.dir / "roto.xlsx"; p.write_bytes(b"no es un zip")
        self.assertEqual(formatos._extra_xlsx(p), [])


if __name__ == "__main__":
    unittest.main()
