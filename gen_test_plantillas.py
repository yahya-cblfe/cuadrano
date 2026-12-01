"""Templates test set: fictitious copies of the layouts real suppliers and real autónomos use, in datos/test_plantillas
+ respuestas.csv (same format as score_test.py). Same positions, labels and quirks as the originals, fake names and NIFs:
  - Amazon: corrections, the Spanish branch, a seller from outside the EU («el IVA ha sido declarado por Amazon»),
    and a Spanish seller whose long name wraps next to my name and NIF (no «Emisor/Receptor» anywhere);
  - an electronics shop (supplier block on top, «Datos de facturación»), twice with the same amounts and another number;
  - a marketplace seller's own invoice («B / 41», 4-decimal prices, «Observaciones: base %IVA cuota»);
  - an autónomo's own two-column invoices with no labels (left = me, right = client), 10 % and 21 % mixed in sections,
    English number format (1,740.00 €) and a foreign client with a hyphenated NIE;
  - a phone bill from an operator not in the known list, Orange-group layout: my data on top, «Titular:», device
    instalments outside the VAT total and the operator's CIF only in a legal line printed sideways in the margin.
Reads only the client's name/NIF from facturas.db (read-only).
Usage: python gen_test_plantillas.py --cliente-id N   then   python tools/banco.py --cliente-id N --dirs datos/test_plantillas"""
import argparse, csv, random, shutil, sqlite3, textwrap
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ap = argparse.ArgumentParser(); ap.add_argument("--cliente-id", type=int, required=True)
ap.add_argument("--out", default="datos/test_plantillas"); ARGS = ap.parse_args()
BASE = Path(__file__).resolve().parent
random.seed(20261018)
OUT = BASE / ARGS.out
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
con = sqlite3.connect((BASE / "facturas.db").as_uri() + "?mode=ro", uri=True)
MI_NOMBRE, MI_NIF = con.execute("select nombre,nif from clientes where id=?", (ARGS.cliente_id,)).fetchone(); con.close()
eur = lambda x: f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")   # 1.234,56
usd = lambda x: f"{x:,.2f}"                                                          # 1,234.56 (own invoices made with an English template)

F, FB = "Helvetica", "Helvetica-Bold"
for nombre, fichero in (("Arial", "arial.ttf"), ("Arial-Bold", "arialbd.ttf")):   # Arial has «à», «•», «–»; Helvetica as fallback
    try: pdfmetrics.registerFont(TTFont(nombre, fichero)); F, FB = ("Arial", FB) if nombre == "Arial" else (F, "Arial-Bold")
    except Exception: pass
ANCHO = None   # Amazon prints «（NIF / CIF）：» with full-width brackets: needs a CJK font
for fichero in ("msgothic.ttc", "msyh.ttc", "NotoSansCJK-Regular.ttc"):
    try: pdfmetrics.registerFont(TTFont("CJK", fichero, subfontIndex=0)); ANCHO = "CJK"; break
    except Exception: continue


def cif(letra, d7):
    s = sum(int(d7[i]) for i in (1, 3, 5)) + sum(sum(divmod(2 * int(d7[i]), 10)) for i in (0, 2, 4, 6))
    c = (10 - s % 10) % 10
    return letra + d7 + (str(c) if letra in "ABEH" else "JABCDEFGHI"[c])


def nie(letra, d7): return letra + d7 + "TRWAGMYFPDXBNJZSQVHLCKE"[int(str("XYZ".index(letra)) + d7) % 23]


def pdf(path, *pages):
    """Each item: (x, top, text[, size[, bold[, angle]]]). x < 0 right-aligns the text at -x (amounts in columns);
    angle 90 writes it bottom to top from (x, top) (legal footers printed sideways in the margin)."""
    c = canvas.Canvas(str(path), pagesize=A4); W, H = A4
    for items in pages:
        for it in items:
            x, y, txt = it[:3]; size = it[3] if len(it) > 3 else 8.5
            fuente = FB if len(it) > 4 and it[4] else F
            if ANCHO and any(ord(ch) > 0x3000 for ch in txt): fuente = ANCHO
            c.setFont(fuente, size)
            if len(it) > 5 and it[5]:
                c.saveState(); c.translate(x, H - y); c.rotate(it[5]); c.drawString(0, 0, txt); c.restoreState(); continue
            (c.drawRightString if x < 0 else c.drawString)(abs(x), H - y - size * 0.75, txt)
        c.setFont(F, 6); c.drawString(28, 12, "Documento de prueba - datos ficticios"); c.showPage()
    c.save()


def col(x, y, lineas, paso=12.0, size=8.5, bold=False):
    return [(x, y + k * paso, l, size, bold) for k, l in enumerate(lineas) if l]


rows = []
def row(name, tipo, numero, fecha, em, re_, base, iva, irpf, total):
    rows.append([name, tipo, numero, fecha, em, re_, round(base, 2), round(iva, 2), round(irpf, 2), round(total, 2)])


# ---------------------------------------------------------------- Amazon
AMZ_LU, AMZ_ES = "LU20260743", "W0184081H"   # Amazon EU S.à r.l. and its Spanish branch: public company numbers
LEGAL_LU = ["Nº Registro Integrado Industrial 6297 (AEE) • Nº Registro Pilas 1004 • Código de control ecológico:", "LU-BIO-04",
            "Amazon EU S.à r.l. - 38 avenue John F. Kennedy, L-1855 Luxemburgo",
            f"R.C.S. Luxemburgo: B 101818 • Capital Social: 37.500 EUR • Número de Registro de IVA: {AMZ_LU}"]
LEGAL_ES = [f"Amazon EU S.à r.l., Sucursal en España – Calle de Ramírez de Prado 5, 28045 Madrid • NIF {AMZ_ES}",
            "Registro Mercantil de Madrid • Tomo 33.150 • Folio 1 • Hoja M-596.721"]
DIR = ["C/ Mayor 12, Portal 1", "Teruel, Teruel, 44001", "ES"]


def amazon(nombre, *, numero, fecha, pedido, fecha_pedido, vendido, iva_vendedor, items, envio=0.0, correccion_de="",
           declarado=False, nif_aparte=False, titulo=True, legal=LEGAL_LU, pie=(), lineas_nombre=1):
    """items: (description, qty, unit price with VAT, VAT %[, extra lines]). Amounts as Amazon prints them: VAT-inclusive
    lines, «Total», then the VAT table «IVA % | Precio total (IVA excluido) | IVA» (base = total / 1,21) and its
    «Total base cuota» row. vendido: seller name lines (lineas_nombre of them, wrapped as in the header) + address."""
    doc = "documento" if correccion_de else "factura"
    nif_cli = f"（NIF / CIF）：{MI_NIF}" if nif_aparte else ""
    nombre_cli = MI_NOMBRE.upper() if not nif_aparte else MI_NOMBRE
    p = [(-560, 30, "Factura", 16, True)] if titulo else []
    p += [(342, 72, "Pagado", 9, True)]
    ref = "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789") for _ in range(28))
    if correccion_de: p += [(342, 90, f"Esta es una corrección para documento {correccion_de}"), (342, 105, f"Nº de referencia de pago {ref}")]
    else: p += [(342, 90, "Nº de referencia de pago"), (342, 105, ref)]
    y = 117
    for k, linea in enumerate(vendido[:lineas_nombre]): p.append((342, y, ("Vendido por " if not k else "") + linea, 8.5, True)); y += 15
    if not declarado: p.append((342, y, f"IVA {iva_vendedor}")); y += 15
    p += col(63, 150, [f"{nombre_cli} {MI_NIF}" if not nif_aparte else nombre_cli, nif_cli] + DIR, 12.5)
    det = [(f"Fecha del {doc}" if correccion_de else "Fecha de la factura/Fecha de la entrega", fecha),
           (f"Número del {doc}" if correccion_de else "Número de la factura", numero)] + \
          ([(f"Número del {doc} original", correccion_de), ("", fecha)] if correccion_de else [])
    lineas = [it[:4] + (textwrap.wrap(it[0], 40) + list(it[4:]),) for it in items]
    if envio is not None: lineas.append(("Envío", 1, envio, items[0][3], ["Envío"]))
    incl = {}
    for desc, qty, pu, tipo, _ in lineas: incl[tipo] = round(incl.get(tipo, 0) + qty * pu, 2)
    base_tab = {t: round(v / (1 + t / 100), 2) for t, v in incl.items()}
    cuotas = {t: round(v - base_tab[t], 2) for t, v in incl.items()}
    total = round(sum(incl.values()), 2)
    det.append(("Total pendiente", f"{eur(total)} €"))
    y = max(159 if correccion_de else 147, y - 3)
    for k, v in det:
        if k: p.append((344, y, k, 7 if not correccion_de else 8.5))
        p.append((475 if correccion_de else 483, y, v)); y += 13.5
    if declarado:
        p += [(344, y + 18, "El IVA ha sido declarado por"), (467, y + 18, "Amazon EU S.a.r.L."), (344, y + 36, "IVA"), (467, y + 36, AMZ_LU)]
    p.append((34, 255, "Si tienes preguntas sobre tus pedidos, visita www.amazon.es/contact-us"))
    p += [(35, 279, "Dirección de facturación", 8.5, True), (211, 279, "Dirección de envío", 8.5, True), (386, 279, "Vendido por", 8.5, True)]
    cli = [f"{MI_NOMBRE} {MI_NIF}" if not nif_aparte else MI_NOMBRE, nif_cli] + DIR
    p += col(35, 292, cli, 13) + col(211, 292, cli, 13) + col(386, 294, vendido + [iva_vendedor and f"IVA {iva_vendedor}"], 13)
    p += [(34, 380, "Información del pedido", 10, True), (35, 398, "Fecha del pedido"), (154, 398, fecha_pedido),
          (35, 410, "Número del pedido"), (154, 410, pedido), (38, 431, f"Detalles de la {doc}", 10, True)]
    p += [(38, 455, "Descripción", 8, True), (307, 455, "Cant.", 8, True), (346, 455, "P. Unitario", 8, True), (407, 455, "IVA %", 8, True),
          (448, 455, "P. Unitario", 8, True), (513, 455, "Precio total", 8, True),
          (346, 467, "(IVA excluido)", 7), (448, 467, "(IVA incluido)", 7), (513, 467, "(IVA incluido)", 7)]
    y = 485
    for desc, qty, pu, tipo, texto in lineas:
        sin = round(pu / (1 + tipo / 100), 2)
        p += [(38, y, texto[0]), (-326, y, str(qty) if desc != "Envío" else ""), (-400, y, f"{eur(sin)} €"), (-430, y, f"{tipo}%" if desc != "Envío" else ""),
              (-500, y, f"{eur(pu)} €"), (-560, y, f"{eur(round(qty * pu, 2))} €")]
        p += col(38, y + 12, texto[1:], 12); y += 21 + 12 * len(texto[1:])
    p += [(298, y, "Total", 9, True), (-560, y, f"{eur(total)} €", 9, True)]; y += 24
    p += [(350, y, "IVA %", 8, True), (448, y, "Precio total", 8, True), (545, y, "IVA", 8, True), (441, y + 12, "(IVA excluido)", 7)]; y += 33
    for tipo in sorted(base_tab):
        p += [(356, y, f"{tipo}%"), (-500, y, f"{eur(base_tab[tipo])} €"), (-560, y, f"{eur(cuotas[tipo])} €")]; y += 21
    p += [(301, y, "Total", 9, True), (-500, y, f"{eur(sum(base_tab.values()))} €", 9, True), (-560, y, f"{eur(sum(cuotas.values()))} €", 9, True)]
    p += col(28, 735, list(pie) + legal, 12, 6.5) + [(511, 807, "Página 1 de 1", 7)]
    pdf(OUT / nombre, p)
    return round(sum(base_tab.values()), 2), round(sum(cuotas.values()), 2), total


# 1) Correction of a document sold by Amazon EU itself, Luxembourg VAT only (no Spanish NIF printed anywhere)
b, i, t = amazon("amazon_correccion_lu.pdf", numero="LU65QRT2KAEUI", fecha="14 septiembre 2026", pedido="405-2871190-3304417",
                 fecha_pedido="12 septiembre 2026", correccion_de="LU6ABCD1EAEUI", titulo=False, vendido=["Amazon EU S.à r.l.", "38 avenue John F. Kennedy", "L-1855 Luxemburgo", "LU"],
                 iva_vendedor=AMZ_LU, items=[("Hub USB-C 7 en 1 con HDMI 4K, lector de tarjetas SD/TF y carga PD 100W", 1, 49.90, 21, "ASIN: B0CX7Q1MRT")])
row("amazon_correccion_lu.pdf", "gasto", "LU65QRT2KAEUI", "2026-09-14", AMZ_LU, MI_NIF, b, i, 0, t)

# 2) Correction by Amazon's Spanish branch: customer name in capitals with the NIF on the same line, long item description
b, i, t = amazon("amazon_sucursal_es.pdf", numero="ES61KLM3PAEUS", fecha="02 octubre 2026", pedido="171-6634021-9918302",
                 fecha_pedido="02 octubre 2026", correccion_de="ES61HDR8WAEUS", titulo=False,
                 vendido=["Amazon EU S.à r.l., Sucursal en España", "Calle de Ramírez de Prado 5", "28045 Madrid", "España"], iva_vendedor="ES" + AMZ_ES,
                 items=[("Fuente de alimentación modular 850W 80 Plus Gold con ventilador silencioso de 135 mm y cables planos – "
                         "Incluye adaptador 12VHPWR para tarjetas gráficas de nueva generación", 1, 75.00, 21, "ASIN: B0D3J8VQ2N")], legal=LEGAL_LU + LEGAL_ES)
row("amazon_sucursal_es.pdf", "gasto", "ES61KLM3PAEUS", "2026-10-02", AMZ_ES, MI_NIF, b, i, 0, t)

# 3) Seller from outside the EU: Amazon is the deemed supplier («El IVA ha sido declarado por Amazon EU»), NIF on its own line
b, i, t = amazon("amazon_vendedor_hk.pdf", numero="ES61WQZ7TAEUD", fecha="28.08.2026", pedido="403-1187720-6650339", fecha_pedido="27.08.2026",
                 vendido=["BRIGHTWAY TECH (HK) LIMITED", "20 SHEUNG YUET RD", "FLAT 4-A G/F INTERNATIONAL PLAZA",
                          "KOWLOON BAY KLN, HONG KONG, 999077", "HK"], iva_vendedor="", declarado=True, nif_aparte=True,
                 items=[("SSD NVMe 2TB M.2 2280 PCIe Gen4 hasta 7.000 MB/s", 1, 99.99, 21, "ASIN: B0DPQ4LW7X")],
                 pie=["El IVA ha sido declarado por Amazon en el país de entrega"])
row("amazon_vendedor_hk.pdf", "gasto", "ES61WQZ7TAEUD", "2026-08-28", AMZ_LU, MI_NIF, b, i, 0, t)

# 4) Spanish seller using Amazon's VAT service: its long name wraps right next to my name + NIF, and nothing says emisor/receptor
VEND_ES = cif("B", "6519027")
b, i, t = amazon("amazon_vendedor_es.pdf", numero="ES5XKQ2RTAEUI", fecha="09.10.2026", pedido="408-5520913-2276114", fecha_pedido="08.10.2026",
                 vendido=["Suministros y Material Eléctrico del", "Mediterráneo Online S.L.", "Polígono Can Mascaró, Nave 7", "08700 Igualada", "ES"],
                 iva_vendedor="ES" + VEND_ES, lineas_nombre=2,
                 items=[("Pinza amperimétrica digital True RMS 600A AC/DC con NCV", 1, 89.00, 21, "ASIN: B0BTR5K2PL"),
                        ("Juego de 6 destornilladores aislados 1000V VDE", 2, 30.00, 21, "ASIN: B07ZQK1N4M")],
                 legal=["Factura emitida por el vendedor mediante el servicio de cálculo de IVA de Amazon."])
row("amazon_vendedor_es.pdf", "gasto", "ES5XKQ2RTAEUI", "2026-10-09", VEND_ES, MI_NIF, b, i, 0, t)


# ---------------------------------------------------------------- Electronics shop: supplier block on top, «Datos de facturación»
TIENDA = cif("B", "3041758")
def tienda(nombre, numero, fecha, pedido):
    b = 206.61; i = round(b * .21, 2)
    p = [(-560, 33, "Tecnocomponentes del Segura SLU", 9, True), (-560, 45, "Avda Europa, 9, Pol.Ind. Los Llanos"),
         (-560, 57, "30840. Alhama de Murcia.Murcia"), (-560, 69, f"CIF:{TIENDA}"), (239, 102, "FACTURA", 16, True),
         (28, 153, "Datos de facturación", 9, True)]
    p += col(32, 171, [f"Nombre: {MI_NOMBRE}", "Dirección: C/ Mayor 12", "Población: Teruel", "CP: 44001", f"NIF/CIF: {MI_NIF}", "Teléfono: 600112233"])
    p += [(36, 264, "Factura", 8.5, True), (171, 264, "Fecha", 8.5, True), (306, 264, "Método de pago", 8.5, True), (440, 264, "Pedido", 8.5, True),
          (36, 276, numero), (171, 276, fecha), (306, 276, "Tarjeta - Redsys"), (440, 276, pedido)]
    p += [(32, 315, "Código", 8, True), (113, 315, "Artículo", 8, True), (416, 315, "Precio", 8, True), (483, 315, "Und", 8, True), (530, 315, "Total", 8, True),
          (32, 333, "10931552"), (113, 333, "Placa Base ASUS PRIME B650M-A WIFI II mATX"), (-445, 333, eur(b)), (499, 333, "1"), (-560, 333, eur(b)),
          (113, 345, "Socket AM5 DDR5 PCIe 5.0 M.2"),
          (32, 363, "20006"), (113, 363, "Abono de portes"), (-445, 363, "-4,99"), (499, 363, "1"), (-560, 363, "-4,99"),
          (32, 384, "1"), (113, 384, "Portes"), (-445, 384, "4,99"), (499, 384, "1"), (-560, 384, "4,99")]
    p += [(69, 417, "Base imponible", 8, True), (203, 417, "IVA %", 8, True), (324, 417, "IVA", 8, True), (392, 417, "Recargo %", 8, True), (513, 417, "Recargo", 8, True),
          (-150, 438, eur(b)), (223, 438, "21"), (-340, 438, eur(i)), (429, 438, "0,00"), (537, 438, "0,00"),
          (299, 462, "TOTAL A PAGAR", 10, True), (-560, 462, f"{eur(b + i)} €", 10, True), (474, 783, "1/1", 7),
          (28, 798, f"- Inscrita en el Registro Mercantil de Murcia, Tomo 2.917, Folio 104, Hoja MU-71.204 - CIF {TIENDA}", 6),
          (28, 810, "- Periodo de devolución de 30 días desde la recepción del pedido", 6)]
    pdf(OUT / nombre, p)
    row(nombre, "gasto", numero, f"{fecha[6:]}-{fecha[3:5]}-{fecha[:2]}", TIENDA, MI_NIF, b, i, 0, b + i)

# 5-6) Same supplier, same amounts, different number and date: two real purchases, not a duplicate
tienda("tienda_twin_a.pdf", "402026091187", "12/09/2026", "6022026511380")
tienda("tienda_twin_b.pdf", "402026100342", "03/10/2026", "6022026589021")


# ---------------------------------------------------------------- 7) Marketplace seller's own invoice: client block on the right
SELLER = cif("B", "8607314")
b = 247.11; i = round(b * .21, 2)
p = col(110, 27, ["INFORMATICA DIGITALMICRO SL", "CL Albasanz, 81 3º A", "28037  MADRID"], 12, 8.5, True)
p += [(313, 60, "Cliente:"), (110, 63, "CIF.:"), (144, 63, SELLER), (110, 72, "Teléfono:"), (144, 72, "913307745"), (199, 72, "Fax:"),
      (110, 84, "e-Mail:"), (144, 84, "info@digitalmicro.es"), (313, 84, f" {MI_NOMBRE}"), (313, 108, "  C/ Mayor Nº12"),
      (87, 126, "FACTURA", 11, True), (313, 132, "44001 - TERUEL"),
      (26, 144, "Número", 8, True), (87, 144, "Fecha", 8, True), (155, 144, "Cliente", 8, True), (313, 144, "TERUEL-ESPAÑA"),
      (30, 156, "B / 41"), (78, 156, "14/10/2026"), (150, 156, "43011952"), (313, 156, "CIF/DNI:"), (351, 156, f"ES{MI_NIF}")]
p += [(17, 192, "Artículo", 8, True), (89, 192, "Descripción", 8, True), (344, 192, "Unidades", 8, True), (404, 192, "Precio", 8, True), (489, 192, "Importe(EUR)", 8, True),
      (89, 204, "Albarán nº"), (131, 204, "B / 11.402"), (207, 204, "de fecha"), (241, 204, "13/10/2026")]
lin = [("VARIOS", ["PEDIDO AMAZON: 402-7781203-5590331 DE 13", "PEDIDO AMAZON: 402-7781203-5590331 DE 13"], "0,000", "0,0000", ""),
       ("VARIOS", ["CON GESTIÓN PROPIA DEL PEDIDO", "CON GESTIÓN PROPIA DEL PEDIDO"], "0,000", "0,0000", ""),
       ("RX7600 8G", ["RX 7600 GAMING OC 8G Tarjeta gráfica AMD", "Radeon RX 7600, 8 GB GDDR6, 128 bits, PCIe", "4.0, 2x DisplayPort 1.4a, 2x HDMI 2.1",
                      "", "EAN: 4719331312937", "", "SKU: RX7600 GAMING OC 8G"], "1,000", "247,1074", eur(b)),
       ("ENVIO", ["PRESTASHOP: GASTOS DE ENVIO", "TIPO ENVIO: GESTIONADO VENDEDOR"], "1,000", "0,0000", ""),
       ("PAGO", ["PAGO AMAZON", "PAGO POR: AMAZON"], "1,000", "0,0000", ""),
       ("VARIOS", ["Nota: VENDIDO EN PLATAFORMA:", "Nota: VENDIDO EN PLATAFORMA:"], "0,000", "0,0000", "")]
y = 216
for art, desc, uds, precio, imp in lin:
    p += [(17, y, art), (-390, y, uds), (-445, y, precio)] + ([(-560, y, imp)] if imp else []) + col(89, y, desc, 12); y += 12 * len(desc)
p += [(21, 681, "Importe neto", 8, True), (48, 693, eur(b)), (105, 717, "CONDICIONES", 8, True), (323, 717, "Base IVA", 8, True), (374, 717, "%IVA", 8, True),
      (411, 717, "Cuota IVA", 8, True), (17, 729, "Forma de Pago:"), (80, 729, "AMAZON"), (17, 741, "Observaciones:"), (-372, 741, eur(b)), (375, 741, "21,00"),
      (-460, 741, eur(i)), (102, 765, "VENCIMIENTOS", 8, True), (25, 777, "14-10-2026"), (103, 777, eur(b + i)), (402, 789, "TOTAL(EUR):", 9, True),
      (-560, 789, eur(b + i), 9, True), (72, 813, "**POR FAVOR, INDIQUE EL NÚMERO DE FACTURA EN SUS PAGOS**", 7)]
pdf(OUT / "marketplace_b41.pdf", p)
row("marketplace_b41.pdf", "gasto", "B / 41", "2026-10-14", SELLER, MI_NIF, b, i, 0, b + i)


# ---------------------------------------------------------------- An autónomo's own invoices: two columns, no labels
def propia(nombre, numero, fecha, cliente, nif_cli, nif_impreso, lineas, *, unidad="Horas", cuenta="", tipos=False):
    """lineas: sections [(title or "", [(description, qty or "-", unit price, VAT %)])]. Left column = me, right = client."""
    x2 = 327 if not tipos else 298
    p = [(53, 57, "FACTURA", 15, True), (53, 87, "Fecha de factura:"), (228, 87, fecha), (53, 99, "Número de factura: "), (228, 99, numero),
         (53, 108, "Fecha de vencimiento:"), (228, 108, "XX/XX/XXXX"),
         (53, 135, f"Jardinero {MI_NOMBRE}", 9, True), (x2, 135 if not tipos else 138, cliente, 9, True),
         (53, 165, "Dirección:  C/ Mayor 12 Portal 1 "), (x2, 165, "Dirección: "), (53, 177, f"NIF/CIF {MI_NIF}"), (x2, 177, f"NIF/CIF {nif_impreso}"),
         (53, 192, "CP y ciudad 44001 Teruel "), (x2, 192, "CP y ciudad"), (53, 204, "email"), (x2, 204, "email")]
    p += [(53, 234, "Descripción", 8.5, True), (262, 234, unidad, 8.5, True), (337, 234, "Precio Unitario", 8.5, True)] + \
         ([(411, 234, "%IVA", 8.5, True)] if tipos else []) + [(460 if not tipos else 471, 234, "Precio", 8.5, True)]
    y, base_t, cuota_t = 255, {}, {}
    for titulo, items in lineas:
        if titulo: p.append((53, y, titulo, 8.5, True)); y += 18
        sub = tot = 0.0
        for k, (desc, qty, pu, tipo) in enumerate(items):
            imp = round(pu * (qty if qty != "-" else 1), 2); sub += imp; con_iva = round(imp * (1 + tipo / 100), 2); tot += con_iva
            base_t[tipo] = base_t.get(tipo, 0) + imp
            dy = 3 if k % 3 == 1 else 0   # the description cell sits a few points lower than its amounts on some rows
            p += [(53, y + dy, desc), (-282, y, str(qty)), (-388 if tipos else -392, y, f"{usd(pu)} €")]
            p += [(-391, y, ""), (-440, y, f"{usd(imp)} €"), (412, y, f"{tipo:.2f}"), (-498, y, f"{usd(con_iva)} €")] if tipos else [(-492, y, f"{usd(imp)} €")]
            y += 18
        if tipos:
            p += [(293, y + 3, f"SUBTOTAL {titulo}:"), (-400, y, f"{usd(sub)} €"), (401, y + 3, f"TOTAL {titulo}:"), (-498, y, f"{usd(round(tot, 2))} €")]; y += 27
    if cuenta: p.append((53, y + 12, f"NUMERO DE CUENTA: {cuenta}")); y += 12
    base = round(sum(base_t.values()), 2)
    for tipo in base_t: cuota_t[tipo] = round(base_t[tipo] * tipo / 100, 2)
    iva = round(sum(cuota_t.values()), 2)
    y = max(y + 30, 324) if not tipos else 714
    if tipos:
        p += [(53, y, "Comentarios"), (312, y, "SUBTOTAL:"), (-535, y, f"{usd(base)} €"), (335, y + 12, "IVA:")]
        for k, tipo in enumerate(sorted(base_t)):
            p += [(376, y + 12 + 12 * k, f"{tipo:.2f}%"), (-455, y + 12 + 12 * k, f"{usd(base_t[tipo])} €"), (-535, y + 12 + 12 * k, f"{usd(cuota_t[tipo])} €")]
        p += [(332, y + 36, "IRPF:"), (-545, y + 36, "-"), (311, y + 63, "TOTAL:", 10, True), (-535, y + 63, f"{usd(base + iva)} €", 10, True)]
    else:
        p += [(358, y, "SUBTOTAL:"), (-550, y + 3 if cuenta else y, f"{usd(base)} €"), (387, y + 24, "IVA:"), (-550, y + 24, f"{usd(iva)} €"),
              (384, y + 42, "IRPF:"), (-545, y + 42, "-"), (53, y + 57, "Comentarios"), (375, y + 57, "TOTAL:", 10, True), (-550, y + 57, f"{usd(base + iva)} €", 10, True)]
    pdf(OUT / nombre, p)
    row(nombre, "ingreso", numero, f"{fecha[6:]}-{fecha[3:5]}-{fecha[:2]}", MI_NIF, nif_cli, base, iva, 0, base + iva)

# 8-10) Three monthly invoices to three residents' associations (H CIF): two have exactly the same amount
for n, (cdad, d7, imp) in enumerate([("Comunitat Edifici Llevant", "1720485", 175.00), ("Comunitat Edifici Ponent", "1733162", 175.00),
                                     ("Residencial Tramuntana", "1751907", 330.00)]):
    h = cif("H", d7)
    propia(f"propia_comunidad_{'abc'[n]}.pdf", str(41 + n), "31/07/2026", cdad, h, h, [("", [("Mantenimiento de jardín (Julio) ", "-", imp, 21)])])

# 11) Mixed 21 % / 10 % with sections T1, T1 (their template repeats the title), T2, client CIF with a hyphen, totals per rate
SUPER = cif("B", "1726039")
propia("propia_mixta_t1t2.pdf", "12", "30/06/2026", "SUPERMERCATS COSTA BRAVA, S.L.U", SUPER, f"{SUPER[0]}-{SUPER[1:]}", tipos=True, lineas=[
    ("T1", [("- Mantenimiento de jardín (Abril)", "-", 200.00, 21), ("- Mantenimiento de jardín (Mayo)", "-", 200.00, 21),
            ("- Mantenimiento de jardín (Junio)", "-", 200.00, 21), ("Trabajo por horas (14/05)", 2.0, 30.00, 21),
            ("2 Planta lavanda 3L", 2.0, 12.50, 10), ("Planta olivo 10L", 1.0, 31.00, 10), ("Saco tierra universal 50L", 1.0, 14.00, 10)]),
    ("T1", [("- Mantenimiento de jardín (Abril)", "-", 70.00, 21), ("- Mantenimiento de jardín (Mayo)", "-", 70.00, 21),
            ("- Mantenimiento de jardín (Junio)", "-", 70.00, 21), ("3 Hiedra verde", 3.0, 7.80, 10), ("Máquina sulfatar", 1.0, 15.00, 21)]),
    ("T2", [("- Mantenimiento de jardín (Abril)", "-", 240.00, 21), ("- Mantenimiento de jardín (Mayo)", "-", 240.00, 21),
            ("- Mantenimiento de jardín (Junio)", "-", 240.00, 21), ("Máquina sulfatar", 1.0, 15.00, 21)])])

# 12) Foreign client (French SCI) identified by a Spanish NIE with a hyphen, months as units, bank account printed
EXT = nie("Y", "4830176")
propia("propia_extranjero_nie.pdf", "33", "01/10/2026", "SCI Les Oliviers", EXT, f"{EXT[:-1]}-{EXT[-1]}", unidad="Meses",
       cuenta="ES91 2100 0418 4502 0005 1332", lineas=[("", [("Mantenimiento de jardín de abril a septiembre 2026", 6, 410.00, 21)])])

# ---------------------------------------------------------------- 13) Phone bill from an operator not in the known-suppliers list
# Orange-group layout: my name and NIF on top (envelope window), «Titular:», no «Cliente/Emisor» labels, amounts with 4 decimals
# and «¤» for «€», device instalments outside the VAT total, and the operator's CIF only in a legal line printed sideways
TELECO = cif("A", "6620417")
b = round(25.6198 + 8.2645 + 8.2645, 2); i = round(b * .21, 2); cuotas = 2.9995 + 1.5004
p = [(309, 57, MI_NOMBRE.upper(), 9, True), (309, 70, "Cuenta nº: 40718822"), (309, 82, "Factura nº: F26/0912285117"),
     (309, 94, "Referencia nº: K2290318840"), (309, 105, "NIF/CIF/Pasaporte/NIE/VAT:"), (462, 105, f"{MI_NIF[:-1]}-{MI_NIF[-1]}"),
     (309, 116, "Fecha de Factura: 26 Septiembre 2026"), (309, 127, "Periodo Facturado: 22.08.2026 - 21.09.2026"),
     (56, 138, "Titular:"), (56, 149, MI_NOMBRE.upper()), (56, 160, "Entidad Bancaria:"), (286, 168, MI_NOMBRE.upper()),
     (56, 171, "CAIXABANK, S.A."), (286, 180, "C/ MAYOR 12 PORTAL 1"), (56, 182, "Número de Cuenta (IBAN):"), (286, 192, "44001 TERUEL"),
     (56, 193, "ES12 2100 **** ** 0300****77"), (286, 204, "TERUEL"), (56, 204, "Fecha prevista domiciliación:"), (56, 215, "1 Octubre 2026"),
     (56, 250, "NÚMERO", 8, True), (160, 250, "SERVICIO", 8, True), (-540, 250, "IMPORTE", 8, True),
     (56, 263, "978114508"), (160, 263, "Fibra 600Mb + Fijo Mudéjar"), (-540, 263, "25,6198 ¤"),
     (56, 275, "655019284"), (160, 275, "Tarifa Móvil 5G 60GB"), (-540, 275, "8,2645 ¤"),
     (56, 287, "655019302"), (160, 287, "Tarifa Línea adicional 5G 60GB"), (-540, 287, "8,2645 ¤"),
     (160, 305, "Base Imponible Exenta"), (-540, 305, "0,0000 ¤"), (160, 317, "Base Imponible"), (-540, 317, f"{b:.4f}".replace(".", ",") + " ¤"),
     (160, 329, "IVA [21%]"), (-540, 329, f"{b * .21:.4f}".replace(".", ",") + " ¤"), (160, 343, "Sub Total a pagar", 8.5, True),
     (-540, 343, f"{eur(b + i)} ¤", 8.5, True), (56, 370, "Otros", 8, True), (-540, 370, "IMPORTE", 8, True),
     (56, 382, "Cuota dispositivo 7 de 24"), (-540, 382, "2,9995 ¤"), (56, 393, "* 24 cuotas mensuales de 2,9995 Euros (XIAOMI REDMI NOTE 14 128GB)", 7),
     (56, 405, "Cuota dispositivo 7 de 24"), (-540, 405, "1,5004 ¤"), (56, 416, "* 24 cuotas mensuales de 1,5004 Euros (AURICULARES BT)", 7),
     (160, 434, "Total a pagar", 9, True), (-540, 434, f"{eur(round(b + i + cuotas, 2))} ¤", 9, True),
     (56, 470, "Puede consultar sus tarifas en www.fibramudejar.example", 7), (500, 820, "Página 1 de 1", 7),
     (22, 800, f"Fibra Mudéjar Telecom S.A. Sociedad Unipersonal Calle Ronda 14, 44001 Teruel CIF: {TELECO[0]}-{TELECO[1:]} "
               "Registro Mercantil de Teruel al tomo 3.104, folio 77, hoja TE-8.210", 6, False, 90)]
pdf(OUT / "teleco_desconocida.pdf", p)
row("teleco_desconocida.pdf", "gasto", "F26/0912285117", "2026-09-26", TELECO, MI_NIF, b, i, 0, b + i)

with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"])
    w.writerows(rows)
print("files:", len(rows))
