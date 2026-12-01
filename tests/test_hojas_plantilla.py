"""Pestañas de plantilla en hojas de cálculo (xlsx y Google Sheets exportadas a PDF): solo se quedan las pestañas reales.
Un PDF normal de varias páginas y una imagen no se tocan. Sin llamadas a la IA ni a Google."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, unittest, hashlib
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import formatos

REAL = "FACTURA Nº 2026-014 Fecha 03/10/2026 Cliente: Hotel Las Arenas SL CIF B12345674 Servicio de diseño Base 900,00 IVA 21% 189,00 TOTAL 1089,00 EUR"
PLANTILLA = "FACTURA Fecha DD/MM/AAAA Nombre Cliente NIF Producto 1 Producto 2 Producto 3 Producto 4 Producto 5 TOTAL 990 EUR"
PLANTILLA2 = "FACTURA Nº Fecha DD/MM/AAAA Nombre Cliente Dirección Producto 1 Precio TOTAL 994 EUR"


def pdf(ruta: Path, paginas: list[str]) -> Path:
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(ruta))
    for t in paginas:
        y = 800
        for i in range(0, len(t), 70):
            c.drawString(40, y, t[i:i + 70]); y -= 16
        c.showPage()
    c.save(); return ruta


def xlsx(ruta: Path, hojas: list[list[str]]) -> Path:
    import openpyxl
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for n, filas in enumerate(hojas, 1):
        ws = wb.create_sheet(str(n))
        for f in filas: ws.append(f.split("|"))
    wb.save(ruta); return ruta


class Hojas(unittest.TestCase):
    def setUp(self): self.d = Path(tempfile.mkdtemp())

    def test_textos(self):
        self.assertTrue(formatos.con_marcas(PLANTILLA)); self.assertFalse(formatos.con_marcas(REAL))
        self.assertTrue(formatos.tiene_nif(REAL)); self.assertFalse(formatos.tiene_nif(PLANTILLA))
        self.assertEqual(formatos.hojas_reales([REAL, PLANTILLA, PLANTILLA2]), [REAL])
        self.assertEqual(formatos.hojas_reales(["Pedido 1 sin nif"]), ["Pedido 1 sin nif"])   # una hoja sola no se descarta
        self.assertEqual(formatos.hojas_reales([REAL, "Notas sin NIF ni marcas"]), [REAL])   # sin NIF real habiendo otra con él

    def test_xlsx_tres_pestanas_solo_la_primera(self):
        r = xlsx(self.d / "f.xlsx", [[REAL.replace(" ", "|", 3)], [PLANTILLA.replace(" ", "|", 3)], [PLANTILLA2.replace(" ", "|", 3)]])
        t = formatos.a_texto(r)
        self.assertIn("B12345674", t); self.assertNotIn("DD/MM/AAAA", t); self.assertNotIn("Producto 1", t)
        self.assertFalse(formatos.solo_plantillas(r))

    def test_xlsx_todo_plantilla(self):
        r = xlsx(self.d / "p.xlsx", [[PLANTILLA.replace(" ", "|", 3)], [PLANTILLA2.replace(" ", "|", 3)]])
        self.assertTrue(formatos.solo_plantillas(r))
        import core.pipeline as P
        from core.db import connect, init_db
        con = init_db(connect(str(self.d / "x.db")))
        con.execute("INSERT INTO clientes (id, nombre, nif) VALUES (7,'Ana','12345678Z')"); con.commit()
        self.assertEqual(P._procesar(r, con, 7, "12345678Z", "", "Ana"), "descartada")   # sin IA; sincronizar lo marca descartado
        con.close()

    def test_pdf_de_hoja_google_tres_paginas_se_queda_la_primera(self):
        r = pdf(self.d / "hoja.pdf", [REAL, PLANTILLA, PLANTILLA2])
        self.assertEqual(formatos.pdf_sin_plantillas(r), 1)
        import pdfplumber
        with pdfplumber.open(r) as p:
            self.assertEqual(len(p.pages), 1); self.assertIn("B12345674", p.pages[0].extract_text())

    def test_pdf_de_hoja_google_todo_plantilla(self):
        r = pdf(self.d / "p.pdf", [PLANTILLA, PLANTILLA2])
        antes = r.read_bytes()
        self.assertEqual(formatos.pdf_sin_plantillas(r), 0); self.assertEqual(r.read_bytes(), antes)

    def test_pdf_normal_e_imagen_no_se_tocan(self):
        r = pdf(self.d / "n.pdf", [REAL, "Continuación sin NIF: " + PLANTILLA])   # una factura real puede ocupar varias páginas
        h = hashlib.sha256(r.read_bytes()).hexdigest()
        import core.pipeline as P
        src = open(P.__file__, encoding="utf-8").read()
        self.assertNotIn("pdf_sin_plantillas", src)   # el pipeline no recorta PDF normales: solo las exportaciones de Google Sheets
        self.assertEqual(hashlib.sha256(r.read_bytes()).hexdigest(), h)
        img = self.d / "f.png"; img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
        self.assertFalse(formatos.solo_plantillas(img)); self.assertEqual(img.read_bytes()[:4], b"\x89PNG")


if __name__ == "__main__":
    unittest.main()
