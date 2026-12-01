import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import sys as _sys; from pathlib import Path as _P; _sys.path.insert(0, str(_P(__file__).resolve().parents[1])); _sys.path.insert(1, str(_P(__file__).resolve().parent))
import os, sqlite3, tempfile, unittest
from pathlib import Path
from unittest import mock
from core import formatos

EMI, REC = "B12345674", "12345678Z"   # NIF ficticios

FACTURAE = f"""<?xml version="1.0" encoding="UTF-8"?>
<fe:Facturae xmlns:fe="http://www.facturae.gob.es/formato/Versiones/Facturaev3_2_2.xml">
 <FileHeader><SchemaVersion>3.2.2</SchemaVersion></FileHeader>
 <Parties>
  <SellerParty><TaxIdentification><PersonTypeCode>J</PersonTypeCode><TaxIdentificationNumber>ES{EMI}</TaxIdentificationNumber></TaxIdentification>
   <LegalEntity><CorporateName>Proveedor Prueba SL</CorporateName></LegalEntity></SellerParty>
  <BuyerParty><TaxIdentification><PersonTypeCode>F</PersonTypeCode><TaxIdentificationNumber>{REC}</TaxIdentificationNumber></TaxIdentification>
   <Individual><Name>Ana</Name><FirstSurname>Prueba</FirstSurname></Individual></BuyerParty>
 </Parties>
 <Invoices><Invoice>
  <InvoiceHeader><InvoiceNumber>0042</InvoiceNumber><InvoiceSeriesCode>A</InvoiceSeriesCode><InvoiceDocumentType>FC</InvoiceDocumentType><InvoiceClass>OO</InvoiceClass></InvoiceHeader>
  <InvoiceIssueData><IssueDate>2026-03-15</IssueDate></InvoiceIssueData>
  <TaxesOutputs>
   <Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>10.00</TaxRate><TaxableBase><TotalAmount>50.00</TotalAmount></TaxableBase><TaxAmount><TotalAmount>5.00</TotalAmount></TaxAmount></Tax>
   <Tax><TaxTypeCode>01</TaxTypeCode><TaxRate>21.00</TaxRate><TaxableBase><TotalAmount>100.00</TotalAmount></TaxableBase><TaxAmount><TotalAmount>21.00</TotalAmount></TaxAmount></Tax>
  </TaxesOutputs>
  <InvoiceTotals><TotalGrossAmountBeforeTaxes>150.00</TotalGrossAmountBeforeTaxes><TotalTaxOutputs>26.00</TotalTaxOutputs><TotalTaxesWithheld>0.00</TotalTaxesWithheld><InvoiceTotal>176.00</InvoiceTotal></InvoiceTotals>
 </Invoice></Invoices>
</fe:Facturae>"""

UBL_CN = f"""<?xml version="1.0" encoding="UTF-8"?>
<CreditNote xmlns="urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
 xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
 xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
 <cbc:ID>CN-7</cbc:ID><cbc:IssueDate>2026-04-02</cbc:IssueDate>
 <cac:BillingReference><cac:InvoiceDocumentReference><cbc:ID>F-100</cbc:ID></cac:InvoiceDocumentReference></cac:BillingReference>
 <cac:AccountingSupplierParty><cac:Party><cac:PartyTaxScheme><cbc:CompanyID>ES{EMI}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>
  <cac:PartyLegalEntity><cbc:RegistrationName>Proveedor Prueba SL</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingSupplierParty>
 <cac:AccountingCustomerParty><cac:Party><cac:PartyTaxScheme><cbc:CompanyID>{REC}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme>
  <cac:PartyLegalEntity><cbc:RegistrationName>Cliente Prueba</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>
 <cac:TaxTotal><cbc:TaxAmount currencyID="EUR">2.10</cbc:TaxAmount>
  <cac:TaxSubtotal><cbc:TaxableAmount currencyID="EUR">10.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="EUR">2.10</cbc:TaxAmount>
   <cac:TaxCategory><cbc:ID>S</cbc:ID><cbc:Percent>21</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:TaxCategory></cac:TaxSubtotal></cac:TaxTotal>
 <cac:LegalMonetaryTotal><cbc:TaxExclusiveAmount currencyID="EUR">10.00</cbc:TaxExclusiveAmount><cbc:TaxInclusiveAmount currencyID="EUR">12.10</cbc:TaxInclusiveAmount><cbc:PayableAmount currencyID="EUR">12.10</cbc:PayableAmount></cac:LegalMonetaryTotal>
</CreditNote>"""

class TestFormatos(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def w(self, name, data):
        p = self.d / name; (p.write_bytes if isinstance(data, bytes) else lambda s: p.write_text(s, encoding="utf-8"))(data); return p

    def test_csv(self):
        t = formatos.a_texto(self.w("f.csv", f"Factura;F-1\nNIF;{EMI}\nTotal;121,00\n"))
        for k in ("F-1", EMI, "121,00"): self.assertIn(k, t)

    def test_xlsx(self):
        import openpyxl
        wb = openpyxl.Workbook(); ws = wb.active; ws.append(["Factura", "F-2"]); ws.append(["NIF", EMI]); ws.append(["Total", 242.5])
        p = self.d / "f.xlsx"; wb.save(p)
        t = formatos.a_texto(p)
        for k in ("F-2", EMI, "242.5"): self.assertIn(k, t)

    def test_docx(self):
        import docx
        doc = docx.Document(); doc.add_paragraph("Factura F-3"); tb = doc.add_table(rows=1, cols=2)
        tb.rows[0].cells[0].text, tb.rows[0].cells[1].text = "NIF", EMI
        p = self.d / "f.docx"; doc.save(p)
        t = formatos.a_texto(p)
        for k in ("F-3", EMI): self.assertIn(k, t)

    def test_webp(self):
        from PIL import Image
        p = self.d / "f.webp"; Image.new("RGB", (40, 30), "white").save(p, "WEBP")
        pngs = formatos.a_imagenes(p)
        self.assertEqual(len(pngs), 1)
        with Image.open(pngs[0]) as im: self.assertEqual((im.format, im.size), ("PNG", (40, 30)))

    def test_facturae(self):
        d = formatos.leer_xml(self.w("f.xml", FACTURAE))
        self.assertEqual(d, {"formato": "facturae", "numero": "A0042", "fecha": "15/03/2026",
            "emisor_nif": EMI, "emisor_nombre": "Proveedor Prueba SL", "receptor_nif": REC, "receptor_nombre": "Ana Prueba",
            "base": 150.0, "iva": 26.0, "irpf": 0.0, "total": 176.0,
            "iva_desglose": [{"tipo": 21, "base": 100.0, "cuota": 21.0}, {"tipo": 10, "base": 50.0, "cuota": 5.0}],
            "rectificativa": False, "factura_rectificada": None})

    def test_ubl_credit_note(self):
        d = formatos.leer_xml(self.w("cn.xml", UBL_CN))
        self.assertEqual(d, {"formato": "ubl", "numero": "CN-7", "fecha": "02/04/2026",
            "emisor_nif": EMI, "emisor_nombre": "Proveedor Prueba SL", "receptor_nif": REC, "receptor_nombre": "Cliente Prueba",
            "base": -10.0, "iva": -2.1, "irpf": 0.0, "total": -12.1,
            "iva_desglose": [{"tipo": 21, "base": -10.0, "cuota": -2.1}],
            "rectificativa": True, "factura_rectificada": "F-100"})

class TestIngest(unittest.TestCase):
    def test_duplicado_por_hash(self):
        db = os.path.join(tempfile.mkdtemp(), "ingest.db")   # BD temporal nueva: nunca una copia de facturas.db
        import core.pipeline as pl
        from core.db import connect, init_db
        con = init_db(connect(db))
        nif = "12345678Z"
        cid = con.execute("INSERT INTO clientes (nombre, nif, negocio) VALUES ('Test Ingest', ?, '')", (nif,)).lastrowid; con.commit()
        f = Path(tempfile.mkdtemp()) / "fac.xml"; f.write_bytes(b"<Invoice>ingest test</Invoice>")
        dato = {"formato": "ubl", "numero": "T-1", "fecha": "10/05/2026", "emisor_nif": nif, "emisor_nombre": "Test",
                "receptor_nif": "B12345674", "base": 100, "iva": 21, "irpf": 0, "total": 121,
                "iva_desglose": [{"tipo": 21, "base": 100.0, "cuota": 21.0}], "rectificativa": False, "factura_rectificada": None}
        with mock.patch.object(pl, "leer", side_effect=lambda r, n: (dict(dato), "")) as m, \
             mock.patch.object(pl.storage, "guardar_fichero", side_effect=lambda k, o: o):
            r1 = pl.ingest_file(cid, f, con=con)
            r2 = pl.ingest_file(cid, f, con=con)
        self.assertEqual(r1["estado"], "ok", r1); self.assertIsInstance(r1["factura_id"], int); self.assertFalse(r1["duplicado"])
        self.assertEqual(r2, {"estado": "duplicado", "factura_id": None, "duplicado": True, "motivo": "mismo fichero (SHA-256)"})
        self.assertEqual(m.call_count, 1)
        row = con.execute("SELECT file_hash, origen, tipo FROM facturas WHERE cliente_id=?", (cid,)).fetchone()
        self.assertEqual((len(row[0]), row[1], row[2]), (64, "upload", "ingreso"))
        con.close(); os.remove(db)

class TestIvaHojas(unittest.TestCase):
    def test_iva_celdas_separadas_por_barra(self):
        """Regresión: 'IVA 21% | 21.00' (texto de XLSX/CSV/ODS) daba iva=2.0 por el '2' de '21%'."""
        from core import motor
        for b, i, t in ((100, 21, 121), (200, 42, 242), (120, 25.2, 145.2)):
            r = motor.totales_impresos(f"Base imponible | {b:.2f}\nIVA 21% | {i:.2f}\nTotal | {t:.2f}")
            self.assertEqual((r["base"], r["iva"], r["total"]), (b, i, t))

class TestFacturasDbEnv(unittest.TestCase):
    def test_ingest_respeta_FACTURAS_DB(self):
        """Con FACTURAS_DB, ingest_file escribe en la BD temporal y no toca el facturas.db del repo."""
        import config, core.pipeline as pl
        repo = Path(config.ROOT) / "facturas.db"
        antes = (repo.stat().st_mtime_ns, repo.stat().st_size) if repo.exists() else None
        tmpdb = Path(tempfile.mkdtemp()) / "t.db"
        f = tmpdb.parent / "fac.xml"; f.write_bytes(b"<Invoice>env test</Invoice>")
        dato = {"formato": "ubl", "numero": "ENV-1", "fecha": "10/05/2026", "emisor_nif": "B12345674", "emisor_nombre": "T",
                "receptor_nif": "12345678Z", "base": 100, "iva": 21, "irpf": 0, "total": 121, "iva_desglose": None,
                "rectificativa": False, "factura_rectificada": None}
        with mock.patch.dict(os.environ, {"FACTURAS_DB": str(tmpdb), "DATABASE_URL": ""}), \
             mock.patch.object(pl, "leer", side_effect=lambda r, n: (dict(dato), "")), \
             mock.patch.object(pl.storage, "guardar_fichero", side_effect=lambda k, o: o):
            con = pl.db()
            cid = con.execute("INSERT INTO clientes (nombre, nif, negocio) VALUES ('T', '12345678Z', '')").lastrowid; con.commit(); con.close()
            r = pl.ingest_file(cid, f)
        self.assertEqual(r["estado"], "ok", r)
        c = sqlite3.connect(tmpdb); self.assertEqual(c.execute("SELECT count(*) FROM facturas").fetchone()[0], 1); c.close()
        self.assertEqual(antes, (repo.stat().st_mtime_ns, repo.stat().st_size) if repo.exists() else None)

if __name__ == "__main__":
    unittest.main()
