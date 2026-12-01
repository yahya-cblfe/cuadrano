"""Real-world test set: 8 fictitious documents of the kinds that break invoice readers, in datos/test_real + respuestas.csv
(same format as score_test.py). Reads only the client's name/NIF from facturas.db (read-only).
Usage: python gen_test_real.py --cliente-id N   then   python tests/score_test.py --cliente-id N --dir datos/test_real"""
import argparse, csv, random, shutil, sqlite3
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ap = argparse.ArgumentParser(); ap.add_argument("--cliente-id", type=int, required=True)
ap.add_argument("--out", default="datos/test_real"); ARGS = ap.parse_args()
BASE = Path(__file__).resolve().parent
random.seed(20261017)
OUT = BASE / ARGS.out
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
con = sqlite3.connect((BASE / "facturas.db").as_uri() + "?mode=ro", uri=True)
MI_NOMBRE, MI_NIF = con.execute("select nombre,nif from clientes where id=?", (ARGS.cliente_id,)).fetchone(); con.close()
eur = lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def font(size, bold=False):
    for f in (("arialbd.ttf" if bold else "arial.ttf"), "DejaVuSans.ttf"):
        try: return ImageFont.truetype(f, size)
        except OSError: continue
    return ImageFont.load_default()


def raster(lines, w=1240, h=1754, noise=40000, blur=1.0, rot=0.0, paper=(250, 248, 240)):
    """A printed-and-scanned page: text on off-white paper, speckles, blur and a slight rotation."""
    im = Image.new("RGB", (w, h), paper); dr = ImageDraw.Draw(im)
    dr.text((80, 80), lines[0], font=font(44, True), fill=(10, 10, 10)); y = 170
    for ln in lines[1:]: dr.text((80, y), ln, font=font(28), fill=(30, 30, 30)); y += 44
    px = im.load()
    for _ in range(noise):
        x, yy = random.randrange(w), random.randrange(h); g = random.randint(120, 225); px[x, yy] = (g, g, g)
    im = im.filter(ImageFilter.GaussianBlur(blur))
    return im.rotate(rot, expand=True, fillcolor=(90, 86, 78)) if rot else im


def text_pdf(path, lines):
    c = canvas.Canvas(str(path), pagesize=A4); W, H = A4
    c.setFont("Helvetica-Bold", 18); c.drawString(40, H - 60, lines[0]); y = H - 100; c.setFont("Helvetica", 10)
    for ln in lines[1:]: c.drawString(40, y, ln); y -= 15
    c.setFont("Helvetica", 7); c.drawString(40, 40, "Documento de prueba - datos ficticios"); c.save()


rows = []
def row(name, tipo, numero, fecha, em, re_, base, iva, irpf, total):
    rows.append([name, tipo, numero, fecha, em, re_, round(base, 2), round(iva, 2), round(irpf, 2), round(total, 2)])


# 1) Scanned PDF (no text layer) of a supplier bill: electricity, 21 % VAT
b, i = 182.40, round(182.40 * .21, 2)
lines = ["FACTURA", "Electra Levante Comercializadora S.L.  CIF B12345674", "Nº factura: EL-2026-004417", "Fecha: 08/05/2026",
         f"Cliente: {MI_NOMBRE}", f"NIF cliente: {MI_NIF}", "Término de potencia ...........  61,20", "Término de energía ............ 121,20",
         f"Base imponible: {eur(b)} €", f"IVA 21%: {eur(i)} €", f"TOTAL A PAGAR: {eur(b + i)} €"]
raster(lines, rot=1.5).save(OUT / "scan_gasto_luz.pdf", "PDF", resolution=150)
row("scan_gasto_luz.pdf", "gasto", "EL-2026-004417", "2026-05-08", "B12345674", MI_NIF, b, i, 0, b + i)

# 2) Scanned PDF of MY income invoice to a company, 15 % IRPF withheld
b, i, r = 1250.00, 262.50, 187.50
lines = ["FACTURA", f"{MI_NOMBRE}  -  NIF {MI_NIF}", "Factura nº 2026/031", "Fecha de expedición: 22/04/2026",
         "Facturar a: Construcciones Ampurdán S.L.  CIF A41022781", "Instalación eléctrica nave 2 ......... 1.250,00",
         f"Base imponible: {eur(b)} €", f"IVA 21%: {eur(i)} €", f"Retención IRPF 15%: -{eur(r)} €", f"TOTAL: {eur(b + i - r)} €"]
raster(lines, rot=-1.0, blur=1.2).save(OUT / "scan_ingreso_irpf.pdf", "PDF", resolution=150)
row("scan_ingreso_irpf.pdf", "ingreso", "2026/031", "2026-04-22", MI_NIF, "A41022781", b, i, r, b + i - r)

# 3) Photo of a petrol-station simplified invoice (no client NIF), 21 % VAT included
tot = 72.60; b = round(tot / 1.21, 2); i = round(tot - b, 2)
lines = ["E.S. LA JONQUERA", "Repsol - Gasóleos Garrotxa S.A.", "CIF A73577256", "FACTURA SIMPLIFICADA", "Nº T-889120   15/06/2026 08:41",
         "Diesel e+  48,20 L x 1,506", f"IMPORTE: {eur(tot)} EUR", f"Base: {eur(b)}   IVA 21%: {eur(i)}", "Gracias por su visita"]
raster(lines, w=760, h=1250, noise=25000, blur=1.3, rot=-4.0, paper=(244, 241, 232)).save(OUT / "ticket_gasolinera.jpg", "JPEG", quality=62)
row("ticket_gasolinera.jpg", "revisar", "T-889120", "2026-06-15", "A73577256", MI_NIF, b, i, 0, tot)

# 4) Restaurant simplified invoice, 10 % VAT (text PDF)
tot = 38.50; b = round(tot / 1.10, 2); i = round(tot - b, 2)
text_pdf(OUT / "ticket_restaurante.pdf", ["Restaurant Can Roca", "CIF B00000000 - Figueres", "FACTURA SIMPLIFICADA Nº 2026-A-7781",
         "Fecha: 03/07/2026", "2 x Menú del día ... 30,00", "1 x Agua ... 2,50", "2 x Café ... 3,00", "Pan ... 3,00",
         f"Base imponible 10%: {eur(b)}", f"Cuota IVA: {eur(i)}", f"TOTAL: {eur(tot)} €"])
row("ticket_restaurante.pdf", "revisar", "2026-A-7781", "2026-07-03", "B00000000", MI_NIF, b, i, 0, tot)

# 5) EU supplier, reverse charge (0 % VAT), English, German VAT number
text_pdf(OUT / "reverse_charge_eu.pdf", ["INVOICE", "Elektro Werkzeug GmbH, Industriestr. 12, 80331 München", "VAT ID: DE811569869",
         "Invoice no.: RE-55120   Date: 2026-03-11", f"Bill to: {MI_NOMBRE}, Spain", f"VAT number: ES{MI_NIF}",
         "Cable tester PRO-400 ................ 640.00", "Net amount: 640.00 EUR", "VAT 0% - Reverse charge (Art. 196 Directive 2006/112/EC)",
         "Total: 640.00 EUR"])
row("reverse_charge_eu.pdf", "gasto", "RE-55120", "2026-03-11", "DE811569869", MI_NIF, 640.00, 0, 0, 640.00)

# 6) Invoice sent as an Excel file
from openpyxl import Workbook
wb = Workbook(); ws = wb.active; ws.title = "Factura"
b, i = 415.00, 87.15
for r_ in (["FACTURA", "", ""], ["Proveedor", "Material Eléctrico Empordà S.L.", ""], ["CIF", "B14016489", ""], ["Nº factura", "MEE-26-0912", ""],
           ["Fecha", "19/08/2026", ""], ["Cliente", MI_NOMBRE, ""], ["NIF cliente", MI_NIF, ""], ["", "", ""],
           ["Concepto", "Cantidad", "Importe"], ["Diferencial 40A", 5, 210.00], ["Cable 2,5 mm (100 m)", 2, 205.00], ["", "", ""],
           ["Base imponible", "", b], ["IVA 21%", "", i], ["TOTAL", "", b + i]):
    ws.append(r_)
wb.save(OUT / "factura_excel.xlsx")
row("factura_excel.xlsx", "gasto", "MEE-26-0912", "2026-08-19", "B14016489", MI_NIF, b, i, 0, b + i)

# 7) MY income invoice, 7 % IRPF (new self-employed), date in words
b, i, r = 600.00, 126.00, 42.00
text_pdf(OUT / "ingreso_irpf7_fecha_letras.pdf", ["FACTURA Nº 2026-0042", f"{MI_NOMBRE} · NIF {MI_NIF}", "Figueres, 15 de marzo de 2026",
         "Cliente: Hotel Empordà S.A. - CIF A75475400", "Revisión instalación cocina .......... 600,00 €",
         f"Base imponible: {eur(b)} €", f"IVA (21%): {eur(i)} €", f"Retención IRPF (7%): -{eur(r)} €", f"Total factura: {eur(b + i - r)} €"])
row("ingreso_irpf7_fecha_letras.pdf", "ingreso", "2026-0042", "2026-03-15", MI_NIF, "A75475400", b, i, r, b + i - r)

# 8) Marketplace invoice: order number vs invoice number, seller vs marketplace
b, i = 54.95, 11.54
text_pdf(OUT / "factura_marketplace.pdf", ["Factura", "Pedido nº 405-1188290-7741021   Fecha del pedido: 01/09/2026",
         "Vendido por: Herramientas Pro Online S.L. - CIF B66666660", "Número de factura: ES-HPO-2026-118823", "Fecha de factura: 02/09/2026",
         f"Facturado a: {MI_NOMBRE} - NIF {MI_NIF}", "Pinza amperimétrica digital ........ 54,95", f"Total sin IVA: {eur(b)} €",
         f"IVA 21%: {eur(i)} €", f"Total: {eur(b + i)} €", "Marketplace operado por Amazon EU S.à r.l."])
row("factura_marketplace.pdf", "gasto", "ES-HPO-2026-118823", "2026-09-02", "B66666660", MI_NIF, b, i, 0, b + i)

# 9) Telecom bill like Jazztel's: customer data on top, no supplier CIF on page 1, "IVA [21%]", "Sub Total a pagar" (base + VAT),
#    "Total a pagar" that adds phone instalments, and a call-detail page with "Total 13 llamadas" (a count, not an amount)
b, i = 46.7483, 9.8172
c = canvas.Canvas(str(OUT / "teleco_jazztel.pdf"), pagesize=A4); W, H = A4; y = H - 60
for ln in ["F A C T U R A", MI_NOMBRE.upper(), "Cuenta nº: 37759458", "Factura nº: S11/5929818847", "Referencia nº: J9413482690",
           f"NIF/CIF/Pasaporte/NIE/VAT: {MI_NIF[:-1]}-{MI_NIF[-1]}", "Fecha factura: 26/09/2026", "Periodo: 01/09/2026 - 30/09/2026", "",
           "NÚMERO SERVICIO IMPORTE", "811510954 Internet + Línea Jazztel 21,4463 €", "607986941 Tarifa Pack Jazz DUO 5G Ilimitado 25,3020 €",
           "Base Imponible Exenta 0,0000 €", f"Base Imponible {b:.4f} €".replace(".", ","), f"IVA [21%] {i:.4f} €".replace(".", ","),
           "Sub Total a pagar 56,57 €", "Otros IMPORTE", "Cuota dispositivo 13 de 24 2,9995 €", "Cuota dispositivo 13 de 24 2,9995 €",
           "Cuota dispositivo 13 de 24 1,5004 €", "Total a pagar 64,06 €", "Puede consultar sus tarifas en www.jazztel.com", "40780700-A"]:
    c.setFont("Helvetica-Bold" if ln.startswith("F A C") else "Helvetica", 14 if ln.startswith("F A C") else 10); c.drawString(40, y, ln); y -= 16
c.showPage(); c.setFont("Helvetica", 9); y = H - 60
for ln in ["Detalle de llamadas", "Fecha/Hora Número Destino Tipo Tarifa Duración Importe"] + \
          [f"0{d}/09/2026 10:1{d} 6{d}0000000 Nacional Pack 0h 00m 3{d}s 0,0000 €" for d in range(1, 10)] + ["Total 13 llamadas 0h 08m 18s 0,0000 €"]:
    c.drawString(40, y, ln); y -= 14
c.save()
row("teleco_jazztel.pdf", "gasto", "S11/5929818847", "2026-09-26", "A82009812", MI_NIF, round(b, 2), round(i, 2), 0, 56.57)

# 10) Scanned supplier invoice (no text layer) with an official VeriFactu QR: the QR carries issuer NIF, number, date and total
import qrcode
b, i = 1234.50, 259.25
vf = f"https://www2.agenciatributaria.gob.es/wlpl/TIKE-CONT/ValidarQR?nif=B12345674&numserie=2026%2FFV-000781&fecha=14-10-2026&importe={b + i:.2f}"
pag = raster(["FACTURA", "Suministros Industriales Girona S.L.  CIF B12345674", "Nº 2026/FV-000781   Fecha 14/10/2026",
              f"Cliente: {MI_NOMBRE}  NIF {MI_NIF}", "Material eléctrico según albarán 4410 ...... 1.234,50",
              f"Base imponible: {eur(b)} €", f"IVA 21%: {eur(i)} €", f"TOTAL: {eur(b + i)} €", "", "QR tributario:", "VERI*FACTU"], rot=0.8)
pag.paste(qrcode.make(vf).convert("RGB").resize((300, 300)), (860, 1080))
pag.save(OUT / "scan_qr_verifactu.pdf", "PDF", resolution=150)
row("scan_qr_verifactu.pdf", "gasto", "2026/FV-000781", "2026-10-14", "B12345674", MI_NIF, b, i, 0, b + i)

# 11) Photographed TicketBAI ticket (Basque Country): simplified invoice, no client NIF, QR with issuer, number and total
tot = 18.70; b = round(tot / 1.21, 2); i = round(tot - b, 2)
tb = f"https://batuz.eus/QRTBAI/?id=TBAI-B12345674-030926-ABCDEFGHIJK-077&s=T&nf=55871&i={tot:.2f}&cr=077"
tk = raster(["TABERNA ZAHARRA", "B12345674 - Bilbao", "FACTURA SIMPLIFICADA", "T55871   03/09/2026 14:02", "2 x Pintxo  6,00",
             "1 x Txakoli  4,50", "2 x Café  4,00", "1 x Agua  4,20", f"TOTAL {eur(tot)} EUR", "IVA 21% incluido", "", "TicketBAI"],
            w=760, h=1400, noise=20000, blur=1.1, rot=-2.5, paper=(244, 241, 232))
tk.paste(qrcode.make(tb).convert("RGB").resize((260, 260)), (250, 1000))
tk.save(OUT / "ticket_ticketbai.jpg", "JPEG", quality=70)
row("ticket_ticketbai.jpg", "revisar", "T55871", "2026-09-03", "B12345674", MI_NIF, b, i, 0, tot)

with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"])
    w.writerows(rows)
print("files:", len(rows))
