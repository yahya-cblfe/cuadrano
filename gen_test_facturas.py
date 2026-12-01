"""Genera facturas de prueba falsas en datos/test + respuestas.csv. No toca facturas.db (solo lectura del NIF)."""
import argparse, csv, random, sqlite3, datetime as dt
_ap = argparse.ArgumentParser(); _ap.add_argument("--cliente-id", type=int, required=True); ARGS = _ap.parse_args()
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from motor import nif_valido

random.seed(20261015)
OUT = Path("datos/test"); OUT.mkdir(parents=True, exist_ok=True)
con = sqlite3.connect((Path(__file__).resolve().parent / "facturas.db").as_uri() + "?mode=ro", uri=True)
MI_NOMBRE, MI_NIF = con.execute("select nombre,nif from clientes where id=?", (ARGS.cliente_id,)).fetchone(); con.close()
L = "TRWAGMYFPDXBNJZSQVHLCKE"
def dni(): n = random.randint(10_000_000, 99_999_999); return f"{n}{L[n % 23]}"
def nie():
    p = random.choice("XYZ"); n = random.randint(1_000_000, 9_999_999)
    return f"{p}{n}{L[int(str('XYZ'.index(p)) + str(n)) % 23]}"
def cif():
    l = random.choice("ABBBBG"); d = f"{random.randint(0, 9_999_999):07d}"
    par = sum(int(d[i]) for i in (1, 3, 5)); imp = sum(sum(divmod(int(d[i]) * 2, 10)) for i in (0, 2, 4, 6))
    return f"{l}{d}{(10 - (par + imp) % 10) % 10}"
EMPRESAS = ["Viveros Empordà SL", "Ferretería Rambla SA", "Gasolinera Figueres SL", "Jardí Verd Costa Brava SL",
            "Hotel Mar Blau SL", "Comunidad Prop. Les Oliveres", "Maquinaria Agrícola Puig SA", "Residencial Sol i Mar",
            "Camping La Pineda SL", "Talleres Garrotxa SL", "Construcciones Roses SL", "Agroservei Alt Empordà SL"]
PERSONAS = ["Marta Puig Serra", "Jordi Vidal Roca", "Anna Ferrer Coll", "Pierre Dubois", "Laura Gómez Ruiz"]
def contraparte():
    if random.random() < 0.7: return random.choice(EMPRESAS), cif()
    return random.choice(PERSONAS), random.choice([dni, nie])()
def fmt(x, es):
    s = f"{x:,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".") if es else s
def fecha():
    a = dt.date(2025, 1, 2); b = dt.date(2026, 10, 10)
    return a + dt.timedelta(days=random.randint(0, (b - a).days))

SERV_ING = ["Servicio profesional", "Mano de obra", "Desplazamiento", "Mantenimiento", "Reparación"]
SERV_GAS = ["Gasoil", "Material", "Herramientas", "Suministros", "Reparación vehículo"]

def datos(i, tipo, iva_rate, irpf):
    nom, nif = contraparte()
    lineas = [(random.choice(SERV_ING if tipo == "ingreso" else SERV_GAS), random.randint(1, 8),
               round(random.uniform(15, 900), 2)) for _ in range(random.randint(1, 4))]
    base = round(sum(q * p for _, q, p in lineas), 2)
    iva = round(base * iva_rate / 100, 2); ret = round(base * 0.15, 2) if irpf else 0.0
    em = (MI_NOMBRE, MI_NIF) if tipo == "ingreso" else (nom, nif)
    re_ = (nom, nif) if tipo == "ingreso" else (MI_NOMBRE, MI_NIF)
    return dict(numero=f"{random.choice(['F', 'FAC-', '2025/', 'A'])}{i:04d}", fecha=fecha(), em=em, re=re_,
                lineas=lineas, base=base, iva=iva, iva_rate=iva_rate, irpf=ret, total=round(base + iva - ret, 2))

def lines_text(d, es):
    f = d["fecha"].strftime("%d/%m/%Y")
    t = ["FACTURA" if es else "FACTURA / INVOICE", f"Nº factura: {d['numero']}", f"Fecha: {f}", "",
         f"Emisor: {d['em'][0]}", f"NIF: {d['em'][1]}", "", f"Cliente: {d['re'][0]}", f"NIF/CIF: {d['re'][1]}", "",
         "Concepto              Cant.   Precio      Importe"]
    for c, q, p in d["lineas"]: t.append(f"{c[:22]:<22}{q:>4}   {fmt(p, es):>10} €  {fmt(q * p, es):>10} €")
    t += ["", f"Base imponible: {fmt(d['base'], es)} €", f"IVA {d['iva_rate']}%: {fmt(d['iva'], es)} €"]
    if d["irpf"]: t.append(f"Retención IRPF 15%: -{fmt(d['irpf'], es)} €")
    t.append(f"TOTAL: {fmt(d['total'], es)} €")
    return t

def pdf(path, lines, layout):
    c = canvas.Canvas(str(path), pagesize=A4); W, H = A4
    font = ["Helvetica", "Times-Roman", "Courier"][layout % 3]
    if layout % 3 == 0:
        c.setFillColorRGB(.15, .45, .25); c.rect(0, H - 70, W, 70, fill=1, stroke=0); c.setFillColorRGB(1, 1, 1)
        c.setFont(font + "-Bold" if font != "Times-Roman" else "Times-Bold", 22); c.drawString(40, H - 45, lines[0])
        c.setFillColorRGB(0, 0, 0); y = H - 110; rest = lines[1:]
    else:
        c.setFont(font, 18); c.drawRightString(W - 40, H - 60, lines[0]); y = H - 100; rest = lines[1:]
    c.setFont(font, 10 if layout % 3 != 2 else 9)
    for ln in rest:
        x = 40 if layout % 2 == 0 or not ln.startswith(("Cliente", "NIF/CIF")) else W / 2
        c.drawString(x, y, ln); y -= 15
    c.setFont(font, 7); c.drawString(40, 40, "Documento de prueba generado automáticamente - datos ficticios")
    c.save()

def jpg(path, lines):
    W, H = 1240, 1754
    im = Image.new("RGB", (W, H), (250, 248, 240)); dr = ImageDraw.Draw(im)
    fnt = random.choice(["arial.ttf", "times.ttf", "cour.ttf", "verdana.ttf"])
    try: F = ImageFont.truetype(fnt, 30); FB = ImageFont.truetype(fnt, 48)
    except OSError: F = FB = ImageFont.load_default()
    dr.text((80, 80), lines[0], font=FB, fill=(0, 0, 0)); y = 180
    for ln in lines[1:]: dr.text((80, y), ln, font=F, fill=(20, 20, 20)); y += 44
    px = im.load()
    for _ in range(40000):
        x, yy = random.randrange(W), random.randrange(H); g = random.randint(120, 220); px[x, yy] = (g, g, g)
    im = im.filter(ImageFilter.GaussianBlur(0.8)).rotate(random.uniform(-6, 6), expand=True, fillcolor=(90, 80, 70))
    im.save(path, "JPEG", quality=random.randint(60, 80))

rows = []
plan = []
rates = [21] * 16 + [10] * 9 + [4] * 6 + [0] * 4 + [21] * 5   # 40 PDF + (último bloque reparte JPG abajo)
for i in range(45):
    plan.append(("ingreso" if i % 5 in (0, 1, 3) else "gasto", rates[i % len(rates)], i >= 40))
irpf_idx = {0, 6, 13, 21, 33, 41}
for i, (tipo, rate, es_jpg) in enumerate(plan, 1):
    irpf = (i - 1) in irpf_idx and tipo == "ingreso"
    d = datos(i, tipo, rate, irpf); es = i % 2 == 0
    name = f"test_{i:02d}_{tipo}{'_irpf' if irpf else ''}_{'es' if es else 'en'}.{'jpg' if es_jpg else 'pdf'}"
    (jpg if es_jpg else lambda p, l: pdf(p, l, i))(OUT / name, lines_text(d, es))
    assert nif_valido(d["em"][1]) and nif_valido(d["re"][1])
    rows.append([name, tipo, d["numero"], d["fecha"].isoformat(), d["em"][1], d["re"][1],
                 d["base"], d["iva"], d["irpf"], d["total"]])

# Trampas (no facturas)
otro = contraparte()
traps = {
 "trampa_contrato_servicios.pdf": ["CONTRATO DE PRESTACIÓN DE SERVICIOS", "En Figueres, a 3 de marzo de 2026.", "REUNIDOS",
   f"De una parte, {MI_NOMBRE}, con NIF {MI_NIF}.", f"De otra, {otro[0]}, con NIF {otro[1]}.",
   "EXPONEN que ambas partes acuerdan el mantenimiento del jardín", "durante 12 meses por importe de 3.600,00 € anuales.",
   "Y en prueba de conformidad firman el presente contrato."],
 "trampa_presupuesto.pdf": ["PRESUPUESTO Nº P-2026-014", "Fecha: 12/05/2026", f"De: {MI_NOMBRE} - NIF {MI_NIF}",
   f"Para: {otro[0]} - NIF {otro[1]}", "Poda de 6 palmeras ........ 900,00 €", "IVA 21% .................... 189,00 €",
   "Total presupuestado ....... 1.089,00 €", "Validez del presupuesto: 30 días. No es una factura."],
 "trampa_nomina.pdf": ["NÓMINA - RECIBO DE SALARIOS", "Periodo: 01/06/2025 - 30/06/2025", "Empresa: Jardí Verd Costa Brava SL",
   f"Trabajador: {MI_NOMBRE}  DNI: {MI_NIF}", "Salario base: 1.350,00 €", "Retención IRPF: -135,00 €",
   "Seguridad Social: -86,40 €", "Líquido a percibir: 1.128,60 €"],
 "trampa_extracto_bancario.pdf": ["EXTRACTO DE CUENTA", "Titular: " + MI_NOMBRE + "  NIF " + MI_NIF,
   "IBAN ES00 0000 0000 0000 0000 0000", "Periodo 01/07/2025 - 31/07/2025",
   "02/07  Transferencia recibida Hotel Mar Blau   +387,20", "10/07  Recibo luz                             -64,13",
   "Saldo final: 2.418,77 €"],
 "trampa_albaran.pdf": ["ALBARÁN DE ENTREGA Nº AL-5531", "Fecha: 18/09/2025", "Proveedor: Viveros Empordà SL",
   f"Cliente: {MI_NOMBRE} - NIF {MI_NIF}", "20 sacos sustrato universal 50L", "5 rollos de malla antihierbas",
   "Mercancía recibida conforme. Firma: ________", "Este documento no es una factura."],
}
for k, (name, lines) in enumerate(traps.items()):
    pdf(OUT / name, lines, k)
    rows.append([name, "revisar", "", "", "", "", "", "", "", ""])

with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"])
    w.writerows(rows)
from collections import Counter
print("files:", len(rows))
print(Counter(r[1] for r in rows))
print("jpg:", sum(r[0].endswith(".jpg") for r in rows), "irpf:", sum(1 for r in rows if r[8] not in ("", 0.0)),
      "es:", sum("_es." in r[0] for r in rows), "en:", sum("_en." in r[0] for r in rows))
print("iva rates:", Counter(round(r[7] / r[6] * 100) for r in rows if r[6] not in ("",)))

