"""Hard test set: ~50 fictitious documents in datos/test_hard + respuestas.csv (same format as score_test.py).
Reads only the client's name/NIF from facturas.db (read-only). Usage: python gen_test_hard.py --cliente-id N"""
import argparse, csv, random, shutil, sqlite3, datetime as dt
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from motor import nif_valido

ap = argparse.ArgumentParser(); ap.add_argument("--cliente-id", type=int, required=True)
ap.add_argument("--out", default="datos/test_hard")
ap.add_argument("--seed", type=int, default=20261016, help="otra semilla = otros ~50 documentos (nombres, NIF, importes, fechas, IVA)")
ARGS = ap.parse_args()
BASE = Path(__file__).resolve().parent
random.seed(ARGS.seed)
OUT = BASE / ARGS.out
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
con = sqlite3.connect((BASE / "facturas.db").as_uri() + "?mode=ro", uri=True)
MI_NOMBRE, MI_NIF = con.execute("select nombre,nif from clientes where id=?", (ARGS.cliente_id,)).fetchone(); con.close()

L = "TRWAGMYFPDXBNJZSQVHLCKE"
def dni(lo=10_000_000): n = random.randint(lo, 99_999_999); return f"{n:08d}{L[n % 23]}"
def dni_cero():  # DNI with leading zero (printed as 8 chars by dropping it)
    n = random.randint(1_000_000, 9_999_999); return f"{n:08d}{L[n % 23]}"
def nie():
    p = random.choice("XYZ"); n = random.randint(1_000_000, 9_999_999)
    return f"{p}{n:07d}{L[int(str('XYZ'.index(p)) + f'{n:07d}') % 23]}"
def cif():
    l = random.choice("ABBBG"); d = f"{random.randint(0, 9_999_999):07d}"
    par = sum(int(d[i]) for i in (1, 3, 5)); imp = sum(sum(divmod(int(d[i]) * 2, 10)) for i in (0, 2, 4, 6))
    return f"{l}{d}{(10 - (par + imp) % 10) % 10}"
EMPRESAS = ["Electro Montseny SL", "Cables y Tubos Llobregat SA", "Distribuciones Eléctricas Maresme SL",
            "Autoservicio Ebro SL", "Comercial Lumen Iberia SA", "Clínica Dental Ripoll SL", "Bar La Plaça SCP",
            "Inmobiliaria Garraf SL", "Taller Mecánico Osona SL", "Hostal Can Roca SL", "Ferretería Vallès SA",
            "Logística Penedès SL", "Gimnàs Nou Estil SL", "Panadería Hermanos Soler SL"]
PERSONAS = ["Núria Casals Pons", "Óscar Martín Llorente", "Helena Bosch i Vila", "John Peterson", "Iñaki Etxeberria"]
def contraparte(kind=None):
    kind = kind or random.choice(["cif", "cif", "cif", "dni", "nie"])
    if kind == "cif": return random.choice(EMPRESAS), cif()
    if kind == "dni0": return random.choice(PERSONAS), dni_cero()
    return random.choice(PERSONAS), (dni() if kind == "dni" else nie())
def fmt(x, es):
    s = f"{abs(x):,.2f}"; s = s.replace(",", "X").replace(".", ",").replace("X", ".") if es else s
    return ("-" if x < 0 else "") + s
def fecha():
    a = dt.date(2025, 1, 2); b = dt.date(2026, 10, 10)
    return a + dt.timedelta(days=random.randint(0, (b - a).days))
def show_nif(n, style):
    if style == "es": return "ES" + n
    if style == "es_sp": return "ES " + n
    if style == "dash": return n[:-1] + "-" + n[-1]
    if style == "8": return n.lstrip("0") if n[0] == "0" else n
    return n

SERV_ING = ["Instalación eléctrica", "Mano de obra", "Desplazamiento", "Boletín CIE", "Revisión cuadro"]
SERV_GAS = ["Cable 2,5mm 100m", "Diferencial 40A", "Gasoil", "Mecanismos", "Bandeja PVC", "Alquiler plataforma"]

def make(i, tipo, rates, irpf_pct=0, kind=None, nif_style="", n_lines=None, credit=False):
    nom, nif = contraparte(kind)
    lines = []
    for k in range(n_lines or random.randint(1, 4)):
        lines.append((random.choice(SERV_ING if tipo == "ingreso" else SERV_GAS), random.randint(1, 6),
                      round(random.uniform(12, 700), 2), rates[k % len(rates)]))
    sign = -1 if credit else 1
    desg = {}
    for _, q, p, r in lines: desg[r] = round(desg.get(r, 0) + q * p, 2)
    base = round(sign * sum(desg.values()), 2)
    cuotas = {r: round(sign * b * r / 100, 2) for r, b in desg.items()}
    iva = round(sum(cuotas.values()), 2)
    ret = round(abs(base) * irpf_pct / 100, 2) * sign if irpf_pct else 0.0
    em = (MI_NOMBRE, MI_NIF) if tipo == "ingreso" else (nom, nif)
    re_ = (nom, nif) if tipo == "ingreso" else (MI_NOMBRE, MI_NIF)
    pref = "R-" if credit else random.choice(["F", "FV-", "2026/", "INV-", "A-"])
    return dict(numero=f"{pref}{i:04d}", fecha=fecha(), em=em, re=re_, lines=lines, desg=desg, cuotas=cuotas,
                base=base, iva=iva, irpf_pct=irpf_pct, irpf=ret, total=round(base + iva - ret, 2), nif_style=nif_style,
                credit=credit, orig=f"F{random.randint(1, 999):04d}" if credit else None)

def text_lines(d, es=True, english=False, extra_pad=0):
    f = d["fecha"].strftime("%d/%m/%Y")
    sh = lambda n: show_nif(n, d["nif_style"]) if n != MI_NIF else n
    if english:
        head = ["CREDIT NOTE" if d["credit"] else "INVOICE", f"Invoice no.: {d['numero']}", f"Date: {f}", "",
                f"From: {d['em'][0]}", f"VAT ID: {sh(d['em'][1])}", "", f"Bill to: {d['re'][0]}", f"VAT ID: {sh(d['re'][1])}", ""]
    else:
        title = "FACTURA RECTIFICATIVA" if d["credit"] else "FACTURA"
        head = [title, f"Nº factura: {d['numero']}", f"Fecha: {f}", ""]
        if d["credit"]: head += [f"Rectifica a la factura {d['orig']} (devolución)", ""]
        head += [f"Emisor: {d['em'][0]}", f"NIF: {sh(d['em'][1])}", "", f"Cliente: {d['re'][0]}", f"NIF/CIF: {sh(d['re'][1])}", ""]
    t = head + ["Concepto                  Cant.   Precio     IVA    Importe" if not english else
                "Description               Qty     Price      VAT    Amount"]
    sg = -1 if d["credit"] else 1
    for c, q, p, r in d["lines"]:
        t.append(f"{c[:24]:<24}{q:>4}   {fmt(p, es):>9} €  {r:>2}%  {fmt(sg * q * p, es):>10} €")
    t += [f"(línea de detalle {k})" for k in range(extra_pad)]
    t.append("")
    if english:
        t.append(f"Subtotal: {fmt(d['base'], es)} €")
        for r in sorted(d["cuotas"], reverse=True): t.append(f"VAT {r}%: {fmt(d['cuotas'][r], es)} €")
        if d["irpf"]: t.append(f"IRPF withholding {d['irpf_pct']}%: -{fmt(abs(d['irpf']), es)} €" if not d["credit"] else f"IRPF withholding {d['irpf_pct']}%: {fmt(-d['irpf'], es)} €")
        t.append(f"TOTAL: {fmt(d['total'], es)} €")
    else:
        t.append(f"Base imponible: {fmt(d['base'], es)} €")
        if len(d["cuotas"]) > 1:
            t.append("Tipo      Base        Cuota")
            for r in sorted(d["cuotas"], reverse=True):
                t.append(f"IVA {r}%   {fmt(sg * d['desg'][r], es)} €   {fmt(d['cuotas'][r], es)} €")
            t.append(f"Cuota IVA: {fmt(d['iva'], es)} €")
        else:
            r = next(iter(d["cuotas"])); t.append(f"IVA {r}%: {fmt(d['iva'], es)} €")
        if d["irpf"]:
            t.append(f"Retención IRPF {d['irpf_pct']}%: {fmt(-d['irpf'], es)} €")
        t.append(f"TOTAL: {fmt(d['total'], es)} €")
    return t

def pdf(path, lines, layout, per_page=None):
    c = canvas.Canvas(str(path), pagesize=A4); W, H = A4
    font = ["Helvetica", "Times-Roman", "Courier"][layout % 3]
    def header(first):
        if first and layout % 3 == 0:
            c.setFillColorRGB(.2, .3, .6); c.rect(0, H - 70, W, 70, fill=1, stroke=0); c.setFillColorRGB(1, 1, 1)
            c.setFont("Helvetica-Bold", 22); c.drawString(40, H - 45, lines[0]); c.setFillColorRGB(0, 0, 0); return H - 110
        c.setFont(font, 18); c.drawRightString(W - 40, H - 60, lines[0] if first else lines[0] + " (cont.)"); return H - 100
    y = header(True); c.setFont(font, 10); n = 0; page = 1
    for ln in lines[1:]:
        if (per_page and n >= per_page) or y < 60:
            c.setFont(font, 8); c.drawString(40, 30, f"Página {page} - continúa en la página siguiente"); c.showPage(); page += 1
            y = header(False); c.setFont(font, 10); n = 0
        c.drawString(40 if layout % 2 == 0 or not ln.startswith(("Cliente", "NIF/CIF", "Bill to")) else W / 2, y, ln); y -= 15; n += 1
    c.setFont(font, 7); c.drawString(40, 40, "Documento de prueba - datos ficticios"); c.save()

def image(path, lines, fmt_="JPEG"):
    W, H = 1240, 1754
    im = Image.new("RGB", (W, H), (248, 246, 238)); dr = ImageDraw.Draw(im)
    fnt = random.choice(["arial.ttf", "times.ttf", "cour.ttf", "verdana.ttf"])
    try: F = ImageFont.truetype(fnt, 28); FB = ImageFont.truetype(fnt, 46)
    except OSError: F = FB = ImageFont.load_default()
    dr.text((80, 80), lines[0], font=FB, fill=(0, 0, 0)); y = 170
    for ln in lines[1:]: dr.text((80, y), ln, font=F, fill=(25, 25, 25)); y += 42
    px = im.load()
    for _ in range(50000):
        x, yy = random.randrange(W), random.randrange(H); g = random.randint(110, 220); px[x, yy] = (g, g, g)
    im = im.filter(ImageFilter.GaussianBlur(0.9)).rotate(random.uniform(-8, 8), expand=True, fillcolor=(85, 80, 72))
    im.save(path, fmt_, **({"quality": random.randint(55, 75)} if fmt_ == "JPEG" else {}))

rows = []
def add(name, d):
    assert nif_valido(d["em"][1]) and nif_valido(d["re"][1]), name
    rows.append([name, "ingreso" if d["em"][1] == MI_NIF else "gasto", d["numero"], d["fecha"].isoformat(),
                 d["em"][1], d["re"][1], d["base"], d["iva"], abs(d["irpf"]) if not d["credit"] else d["irpf"], d["total"]])

i = 0
def nxt(): global i; i += 1; return i
# 1) 14 normal PDFs: new names/NIF types, ES-prefixed, dash, 8-char DNI, 21/10/4 and mixed VAT, IRPF 15/7
specs = [("ingreso", [21], 15, "cif", "es"), ("gasto", [21], 0, "cif", "es_sp"), ("ingreso", [10], 0, "nie", ""),
         ("gasto", [4], 0, "cif", "dash"), ("ingreso", [21], 7, "dni0", "8"), ("gasto", [21, 10], 0, "cif", ""),
         ("ingreso", [21, 10, 4], 15, "cif", "es"), ("gasto", [10, 4], 0, "dni0", "8"), ("ingreso", [21], 7, "dni", ""),
         ("gasto", [21], 0, "nie", "es"), ("ingreso", [4], 0, "cif", ""), ("gasto", [21, 4], 0, "cif", "es"),
         ("ingreso", [21], 15, "dni0", "8"), ("gasto", [10], 0, "cif", "dash")]
for tipo, rates, irpf, kind, st in specs:
    k = nxt(); d = make(k, tipo, rates, irpf, kind, st)
    name = f"hard_{k:02d}_{tipo}_pdf.pdf"; pdf(OUT / name, text_lines(d), k); add(name, d)
# 2) 6 English-format PDFs (1,234.56)
for tipo, rates, irpf, kind, st in [("ingreso", [21], 0, "cif", "es"), ("gasto", [21], 0, "cif", ""),
                                    ("ingreso", [21], 15, "nie", ""), ("gasto", [10, 21], 0, "cif", "es"),
                                    ("ingreso", [21], 7, "cif", ""), ("gasto", [21], 0, "dni", "")]:
    k = nxt(); d = make(k, tipo, rates, irpf, kind, st, n_lines=random.randint(3, 6))
    name = f"hard_{k:02d}_{tipo}_en.pdf"; pdf(OUT / name, text_lines(d, es=False, english=True), k); add(name, d)
# 3) 5 multi-page invoices (totals on page 2)
for tipo, rates, irpf in [("ingreso", [21], 0), ("gasto", [21, 10], 0), ("ingreso", [21], 15), ("gasto", [21], 0), ("ingreso", [10], 7)]:
    k = nxt(); d = make(k, tipo, rates, irpf, None, "", n_lines=random.randint(8, 12))
    name = f"hard_{k:02d}_{tipo}_multipage.pdf"; pdf(OUT / name, text_lines(d, extra_pad=30), k, per_page=38); add(name, d)
# 4) 4 credit notes (negative)
for tipo, rates, irpf in [("ingreso", [21], 0), ("gasto", [21], 0), ("ingreso", [21], 15), ("gasto", [10], 0)]:
    k = nxt(); d = make(k, tipo, rates, irpf, "cif", "", credit=True)
    name = f"hard_{k:02d}_{tipo}_rectificativa.pdf"; pdf(OUT / name, text_lines(d), k); add(name, d)
# 5) 10 photos/scans: JPG and PNG, rotated + noisy
for j, (tipo, rates, irpf, kind, st) in enumerate([("ingreso", [21], 0, "cif", ""), ("gasto", [21], 0, "cif", "es"),
        ("ingreso", [10], 15, "dni", ""), ("gasto", [4], 0, "cif", ""), ("ingreso", [21], 7, "cif", ""),
        ("gasto", [21, 10], 0, "cif", ""), ("ingreso", [21], 0, "nie", ""), ("gasto", [21], 0, "cif", "dash"),
        ("ingreso", [21], 15, "cif", "es"), ("gasto", [10], 0, "dni", "")]):
    k = nxt(); d = make(k, tipo, rates, irpf, kind, st, n_lines=random.randint(1, 3))
    ext = "jpg" if j % 2 == 0 else "png"
    name = f"hard_{k:02d}_{tipo}_foto.{ext}"; image(OUT / name, text_lines(d), "JPEG" if ext == "jpg" else "PNG"); add(name, d)
# 6) 3 exact duplicates (byte copies) -> repetida
for src in (rows[0][0], rows[16][0], rows[30][0]):
    name = "dup_" + src; shutil.copy2(OUT / src, OUT / name)
    rows.append([name, "repetida", "", "", "", "", "", "", "", ""])
# 7) 8 non-invoices -> revisar
o1, o2, o3 = contraparte("cif"), contraparte("cif"), contraparte("cif")
traps = {
 "nofac_presupuesto_1.pdf": ["PRESUPUESTO Nº PR-2026-031", "Fecha: 04/03/2026", f"De: {MI_NOMBRE} - NIF {MI_NIF}",
    f"Para: {o1[0]} - NIF {o1[1]}", "Instalación 12 puntos de luz ...... 1.140,00 €", "Base imponible: 1.140,00 €",
    "IVA 21%: 239,40 €", "TOTAL: 1.379,40 €", "Validez: 30 días. Pendiente de aceptación."],
 "nofac_presupuesto_2.pdf": ["QUOTE / PRESUPUESTO", "Ref: Q-7781  Fecha: 20/05/2026", f"Proveedor: {o2[0]} NIF {o2[1]}",
    f"Cliente: {MI_NOMBRE} NIF {MI_NIF}", "Cuadro eléctrico completo ........ 860,00 €", "IVA 21%: 180,60 €",
    "TOTAL: 1.040,60 €", "Oferta sin compromiso, no válida como factura."],
 "nofac_albaran_1.pdf": ["ALBARÁN Nº ALB-22931", "Fecha: 11/02/2026", f"Proveedor: {o3[0]} - NIF {o3[1]}",
    f"Cliente: {MI_NOMBRE} - NIF {MI_NIF}", "10 x Diferencial 40A", "3 x Rollo cable 2,5mm", "Firma conforme: ______"],
 "nofac_albaran_2.pdf": ["NOTA DE ENTREGA / ALBARÁN", "Nº 5512 - 03/09/2025", f"Emisor: {o1[0]} ({o1[1]})",
    f"Entregado a: {MI_NOMBRE}, NIF {MI_NIF}", "2 x Bandeja PVC 60x200", "Importe orientativo: 145,20 €",
    "Este documento no es una factura; la factura se emitirá a fin de mes."],
 "nofac_newsletter_1.pdf": ["NEWSLETTER OCTUBRE 2026", f"Hola {MI_NOMBRE},", "Ofertas para profesionales: -20% en mecanismos.",
    "Total ahorro hasta 150,00 €. Suscríbete a nuestras novedades.", f"Te escribimos porque tu NIF {MI_NIF} está registrado.",
    "Para darte de baja, responde a este correo."],
 "nofac_newsletter_2.pdf": ["Boletín informativo - Novedades IVA 2026", f"Estimado cliente ({MI_NIF}):",
    "Le recordamos que el modelo 303 del tercer trimestre vence el 20/10/2026.", "Tipos de IVA: 21%, 10%, 4%.",
    "Este boletín es informativo y no requiere acción."],
 "nofac_pedido.pdf": ["PEDIDO DE COMPRA Nº PC-0098", "Fecha: 15/06/2026", f"Comprador: {MI_NOMBRE} - NIF {MI_NIF}",
    f"Proveedor: {o2[0]} - NIF {o2[1]}", "50 x Mecanismo enchufe Schuko", "Importe estimado: 310,00 €", "Pendiente de confirmación."],
 "nofac_proforma.pdf": ["FACTURA PROFORMA Nº PF-118", "Fecha: 02/07/2026", f"Emisor: {MI_NOMBRE} - NIF {MI_NIF}",
    f"Cliente: {o3[0]} - NIF {o3[1]}", "Base imponible: 500,00 €", "IVA 21%: 105,00 €", "TOTAL: 605,00 €",
    "Documento proforma sin validez fiscal."],
}
for k, (name, lines) in enumerate(traps.items()):
    pdf(OUT / name, lines, k); rows.append([name, "revisar", "", "", "", "", "", "", "", ""])

with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"])
    w.writerows(rows)
from collections import Counter
print("files:", len(rows), Counter(r[1] for r in rows))
