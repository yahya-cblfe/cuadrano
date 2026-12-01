"""Documentos de prueba «como los de verdad»: plantillas de uso común (en color, tipo programa de facturación, Excel, Word,
factura de luz, SaaS en inglés), talonarios rellenados a mano y fotografiados, hojas manuscritas, tickets térmicos
arrugados y escaneos malos. Casos fiscales difíciles: varios tipos de IVA, IRPF 15 % y 7 %, recargo de equivalencia,
intracomunitaria / inversión del sujeto pasivo, descuentos y portes, rectificativas, impuesto eléctrico.

Sin pie de «documento de prueba» (para que el modelo no sepa que lo es). Marcas y empresas inventadas. respuestas.csv en
el formato de tests/score_test.py. Uso:
  python tools/gen_realistas.py --cliente-id 3 --seed 1 --out datos/banco/realistas_1"""
import argparse, csv, math, random, shutil, sqlite3, sys
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.motor import nif_valido  # noqa: E402

ap = argparse.ArgumentParser(); ap.add_argument("--cliente-id", type=int, required=True)
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--out", default="datos/banco/realistas_1")
A = ap.parse_args()
random.seed(A.seed)
OUT = ROOT / A.out
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
con = sqlite3.connect((ROOT / "facturas.db").as_uri() + "?mode=ro", uri=True)
YO, MI_NIF = con.execute("select nombre, nif from clientes where id=?", (A.cliente_id,)).fetchone(); con.close()
FD = Path("C:/Windows/Fonts")
for n, f in (("Arial", "arial.ttf"), ("ArialB", "arialbd.ttf"), ("Calibri", "calibri.ttf"), ("CalibriB", "calibrib.ttf"),
             ("Georgia", "georgia.ttf"), ("GeorgiaB", "georgiab.ttf"), ("Mono", "consola.ttf")):
    pdfmetrics.registerFont(TTFont(n, str(FD / f)))
MANO = [str(FD / f) for f in ("Inkfree.ttf", "segoepr.ttf", "segoesc.ttf")]

# ---------- identificadores válidos ----------
L = "TRWAGMYFPDXBNJZSQVHLCKE"
def dni(): n = random.randint(10_000_000, 99_999_999); return f"{n:08d}{L[n % 23]}"
def cif(letra=None):
    letra = letra or random.choice("BBBBAAJ"); d = f"{random.randint(0, 9_999_999):07d}"
    s = sum(int(x) for x in d[1::2]) + sum(sum(divmod(int(x) * 2, 10)) for x in d[0::2]); c = (10 - s % 10) % 10
    return f"{letra}{d}{c}"
def vat_fr():
    from stdnum import luhn
    b = f"{random.randint(10_000_000, 99_999_999)}"; siren = b + luhn.calc_check_digit(b)
    return f"FR{(12 + 3 * (int(siren) % 97)) % 97:02d}{siren}"
def vat_ie():
    d = f"{random.randint(1_000_000, 9_999_999)}"
    return f"IE{d}{'WABCDEFGHIJKLMNOPQRSTUV'[sum(int(x) * w for x, w in zip(d, range(8, 1, -1))) % 23]}"

NOMBRES = ["Viveros El Olivar SL", "Ferretería Santa Ana SL", "Reformas Cantábrico SL", "Gestoría Marín y Asociados SL",
           "Talleres Hermanos Pujol SL", "Imprenta La Moderna SL", "Distribuciones Albufera SA", "Climatización Turia SL",
           "Electricidad Benítez SL", "Transportes Riojanos SL", "Papelería Central Mediterránea SL", "Carpintería Aranda SL"]
PERSONAS = ["Lucía Ferrer Vidal", "Javier Romero Sanz", "Marta Iglesias Prat", "Andrés Molina Ruiz", "Pilar Navarro Gil"]
CALLES = ["C/ Mayor 12", "Av. de la Constitución 45", "C/ San Vicente 7, bajo", "Polígono Las Eras, nave 3", "C/ del Mar 88"]
CIUDADES = ["46001 Valencia", "28014 Madrid", "08013 Barcelona", "41003 Sevilla", "50001 Zaragoza", "15003 A Coruña"]
CONCEPTOS = {21: ["Mano de obra instalación", "Material eléctrico", "Mantenimiento mensual", "Diseño de folleto", "Revisión caldera",
                  "Alquiler de maquinaria", "Asesoría fiscal trimestre", "Tóner impresora", "Portes y transporte"],
             10: ["Menú de trabajo", "Reforma de vivienda (IVA reducido)", "Plantas de temporada", "Alojamiento 1 noche"],
             4: ["Libros técnicos", "Pan y harina", "Revista profesional"]}

def r2(x): return float(f"{x + 1e-9:.2f}")
def eur(x, en=False): s = f"{x:,.2f}"; return s if en else s.replace(",", "X").replace(".", ",").replace("X", ".")
def fecha(): return date(2026, 1, 1) + timedelta(days=random.randint(0, 290))
def fmt_f(d, en=False): return d.strftime("%d %b %Y") if en else d.strftime(random.choice(["%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"]))

rows = []
def anota(nombre, tipo, numero, f, em, re, base, iva, irpf, total):
    for n in (em, re):
        assert not n or n.startswith(("FR", "IE")) or nif_valido(n), (nombre, n)
    rows.append([nombre, tipo, numero, f.isoformat() if f else "", em, re, base, iva, irpf, total])

def doc(kind=None, tipos=(21,), irpf=0.0, n=None, desc=0.0, portes=0.0, re_eq=False, negativo=False):
    """Factura con sus cuentas exactas. kind: 'ingreso' (la emite el cliente) o 'gasto'."""
    kind = kind or random.choice(["ingreso", "gasto"])
    otro = (random.choice(NOMBRES), cif()) if random.random() < .8 else (random.choice(PERSONAS), dni())
    em, re = ((YO, MI_NIF), otro) if kind == "ingreso" else (otro, (YO, MI_NIF))
    lineas = []
    for _ in range(n or random.randint(1, 5)):
        t = random.choice(tipos); q = random.choice([1, 1, 1, 2, 3, 5, 10]); p = r2(random.uniform(8, 450))
        lineas.append([random.choice(CONCEPTOS[t]), q, p, t, r2(q * p)])
    if portes: lineas.append(["Portes", 1, portes, tipos[0], portes])
    if negativo:
        for l_ in lineas: l_[2], l_[4] = -l_[2], -l_[4]
    bases = {}
    for l_ in lineas: bases[l_[3]] = r2(bases.get(l_[3], 0) + l_[4])
    if desc:
        for t in bases: bases[t] = r2(bases[t] * (1 - desc))
    cuotas = {t: r2(b * t / 100) for t, b in bases.items()}
    base, iva = r2(sum(bases.values())), r2(sum(cuotas.values()))
    rec = {t: r2(b * {21: 5.2, 10: 1.4, 4: 0.5}[t] / 100) for t, b in bases.items()} if re_eq else {}
    ret = r2(base * irpf)
    total = r2(base + iva + sum(rec.values()) - ret)
    num = random.choice([f"F{random.randint(2026000, 2026999)}", f"{random.randint(1, 999):03d}/2026", f"A-{random.randint(100, 9999)}",
                         f"2026-{random.randint(1, 500):04d}", f"FV26/{random.randint(1, 900)}"])
    return {"kind": kind, "em": em, "re": re, "lineas": lineas, "bases": bases, "cuotas": cuotas, "base": base, "iva": iva, "rec": rec,
            "irpf": ret, "irpf_pct": irpf, "total": total, "numero": num, "fecha": fecha(), "desc": desc}

def anota_doc(nombre, d, tipo=None):
    anota(nombre, tipo or d["kind"], d["numero"], d["fecha"], d["em"][1], d["re"][1], d["base"], d["iva"], d["irpf"], d["total"])

# ---------- plantillas PDF ----------
PALETAS = [("#1F4E79", "#DCE8F4"), ("#0F6B4F", "#E1F2EA"), ("#8E2B2B", "#F6E3E1"), ("#5B3A8C", "#ECE5F6"), ("#B35C00", "#FBEBD9")]

def _texto(c, x, y, s, f="Arial", t=9, col=colors.black, der=False):
    c.setFont(f, t); c.setFillColor(col)
    (c.drawRightString if der else c.drawString)(x, y, s)

def pdf_color(path, d, estilo):
    """estilo: 'moderna' (banda de color), 'minimal' (título en color, tipo programa online), 'excel' (rejilla), 'word' (serif)."""
    W, H = A4; c = canvas.Canvas(str(path), pagesize=A4)
    fuerte, suave = random.choice(PALETAS)
    F, FB = {"moderna": ("Arial", "ArialB"), "minimal": ("Calibri", "CalibriB"), "excel": ("Calibri", "CalibriB"), "word": ("Georgia", "GeorgiaB")}[estilo]
    neg = d["total"] < 0
    titulo = "FACTURA RECTIFICATIVA" if neg else random.choice(["FACTURA", "Factura", "FACTURA"])
    if estilo == "moderna":
        c.setFillColor(colors.HexColor(fuerte)); c.rect(0, H - 110, W, 110, stroke=0, fill=1)
        c.setFillColor(colors.white); c.circle(70, H - 55, 26, stroke=0, fill=1)
        _texto(c, 58, H - 62, d["em"][0][:2].upper(), FB, 16, colors.HexColor(fuerte))
        _texto(c, 110, H - 50, d["em"][0], FB, 15, colors.white); _texto(c, 110, H - 68, f"NIF {d['em'][1]} · {random.choice(CALLES)}", F, 9, colors.white)
        _texto(c, W - 40, H - 58, titulo, FB, 20, colors.white, der=True); y = H - 150
    else:
        col = colors.HexColor(fuerte)
        _texto(c, 40, H - 60, d["em"][0], FB, 14); _texto(c, 40, H - 76, f"{random.choice(CALLES)} · {random.choice(CIUDADES)}", F, 9)
        _texto(c, 40, H - 90, f"CIF/NIF: {d['em'][1]}", F, 9)
        _texto(c, W - 40, H - 62, titulo, FB, 22 if estilo == "minimal" else 16, col if estilo != "word" else colors.black, der=True)
        y = H - 130
    c.setFillColor(colors.HexColor(suave)); c.roundRect(40, y - 62, 250, 62, 6, stroke=0, fill=1)
    _texto(c, 50, y - 16, "FACTURAR A" if random.random() < .5 else "Cliente", FB, 8, colors.HexColor(fuerte))
    _texto(c, 50, y - 31, d["re"][0], FB, 10); _texto(c, 50, y - 44, f"NIF: {d['re'][1]}", F, 9); _texto(c, 50, y - 56, random.choice(CIUDADES), F, 9)
    for i, (k, v) in enumerate((("Nº factura", d["numero"]), ("Fecha", fmt_f(d["fecha"])), ("Vencimiento", fmt_f(d["fecha"] + timedelta(days=30))))):
        _texto(c, W - 190, y - 16 - 15 * i, k, FB, 9); _texto(c, W - 40, y - 16 - 15 * i, v, F, 9, der=True)
    if neg: _texto(c, 40, y - 80, f"Rectifica a la factura {d['numero'].replace('-', '')}-ORIG por devolución de mercancía", F, 9)
    y -= 100
    cols = [40, 300, 350, 420, 470]
    c.setFillColor(colors.HexColor(fuerte if estilo != "excel" else "#D9D9D9")); c.rect(40, y - 4, W - 80, 18, stroke=0, fill=1)
    for x, h_ in zip(cols, ["Descripción", "Cant.", "Precio", "IVA", "Importe"]):
        _texto(c, x + 4, y + 1, h_, FB, 9, colors.white if estilo != "excel" else colors.black)
    y -= 20
    for i, (con_, q, p, t, imp) in enumerate(d["lineas"]):
        if estilo in ("moderna", "minimal") and i % 2: c.setFillColor(colors.HexColor(suave)); c.rect(40, y - 5, W - 80, 17, stroke=0, fill=1)
        if estilo == "excel": c.setStrokeColor(colors.HexColor("#BFBFBF")); c.rect(40, y - 5, W - 80, 17, stroke=1, fill=0)
        _texto(c, 44, y, con_, F, 9); _texto(c, 344, y, str(q), F, 9, der=True); _texto(c, 414, y, eur(p), F, 9, der=True)
        _texto(c, 460, y, f"{t}%", F, 9, der=True); _texto(c, W - 44, y, eur(imp), F, 9, der=True); y -= 18
    y -= 14
    tot = []
    if d["desc"]: tot.append((f"Descuento {int(d['desc'] * 100)} %", "aplicado"))
    for t in sorted(d["bases"]): tot += [(f"Base imponible {t} %", eur(d["bases"][t])), (f"IVA {t} %", eur(d["cuotas"][t]))]
    for t, v in d["rec"].items(): tot.append((f"Recargo de equivalencia { {21: '5,2', 10: '1,4', 4: '0,5'}[t] } %", eur(v)))
    if d["irpf"]: tot.append((f"Retención IRPF {int(d['irpf_pct'] * 100)} %", "-" + eur(d["irpf"])))
    for k, v in tot: _texto(c, W - 190, y, k, F, 9); _texto(c, W - 44, y, v, F, 9, der=True); y -= 15
    c.setFillColor(colors.HexColor(fuerte)); c.rect(W - 200, y - 10, 160, 24, stroke=0, fill=1)
    _texto(c, W - 192, y - 2, "TOTAL" if random.random() < .6 else "Total a pagar", FB, 11, colors.white)
    _texto(c, W - 48, y - 2, eur(d["total"]) + " €", FB, 11, colors.white, der=True)
    _texto(c, 40, 70, f"Forma de pago: transferencia a ES{random.randint(10, 99)} {random.randint(1000, 9999)} {random.randint(1000, 9999)} "
                      f"{random.randint(10, 99)} {random.randint(10**9, 10**10 - 1)}", F, 8, colors.HexColor("#555555"))
    if d["rec"]: _texto(c, 40, 58, "Operación sujeta a recargo de equivalencia.", F, 8)
    c.save()

def pdf_luz(path):
    """Factura de luz (gasto) con impuesto eléctrico y alquiler del contador dentro de la base, y un gráfico de consumo."""
    W, H = A4; c = canvas.Canvas(str(path), pagesize=A4)
    em = ("Electra Levante Comercializadora SA", cif("A")); f = fecha()
    pot, ene = r2(random.uniform(9, 25)), r2(random.uniform(30, 140))
    ie = r2((pot + ene) * 0.0511269632); alq = r2(random.uniform(0.7, 1.4))
    base = r2(pot + ene + ie + alq); iva = r2(base * 0.21); total = r2(base + iva); num = f"FE26{random.randint(10**7, 10**8 - 1)}"
    c.setFillColor(colors.HexColor("#F2A900")); c.rect(0, H - 90, W, 90, stroke=0, fill=1)
    _texto(c, 40, H - 52, "electra levante", "ArialB", 22, colors.white); _texto(c, W - 40, H - 50, "Tu factura de luz", "ArialB", 14, colors.white, der=True)
    _texto(c, 40, H - 120, f"Titular: {YO}   NIF: {MI_NIF}", "Arial", 10); _texto(c, 40, H - 135, f"Nº de factura: {num}   Fecha de emisión: {fmt_f(f)}", "Arial", 10)
    _texto(c, 40, H - 150, f"Periodo: {fmt_f(f - timedelta(days=31))} - {fmt_f(f)}   CUPS: ES0021{random.randint(10**11, 10**12 - 1)}XY", "Arial", 9)
    c.setFillColor(colors.HexColor("#FFF4D6")); c.roundRect(W - 230, H - 230, 190, 80, 8, stroke=0, fill=1)
    _texto(c, W - 220, H - 175, "Total a pagar", "ArialB", 12); _texto(c, W - 55, H - 210, eur(total) + " €", "ArialB", 22, colors.HexColor("#B35C00"), der=True)
    for i in range(12):
        h = random.uniform(15, 70); c.setFillColor(colors.HexColor("#F2A900" if i == 11 else "#CFCFCF")); c.rect(50 + i * 22, H - 300, 14, h, stroke=0, fill=1)
    _texto(c, 50, H - 315, "Tu consumo en los últimos 12 meses (kWh)", "Arial", 8)
    y = H - 360
    for k, v in (("Término de potencia", pot), ("Término de energía", ene), ("Impuesto sobre la electricidad (5,11 %)", ie),
                 ("Alquiler de equipos de medida", alq), ("Base imponible", base), ("IVA 21 %", iva), ("TOTAL FACTURA", total)):
        _texto(c, 60, y, k, "ArialB" if k.isupper() or k.startswith("Base") else "Arial", 10); _texto(c, W - 60, y, eur(v) + " €", "Arial", 10, der=True); y -= 18
    _texto(c, 40, 60, f"Electra Levante Comercializadora SA · CIF {em[1]} · Atención al cliente 900 000 000 · Origen de la electricidad: 41 % renovable", "Arial", 7)
    c.save()
    anota(path.name, "gasto", num, f, em[1], MI_NIF, base, iva, 0.0, total)

def pdf_saas(path):
    """Recibo de software en inglés de una empresa irlandesa: inversión del sujeto pasivo, sin IVA (gasto)."""
    W, H = A4; c = canvas.Canvas(str(path), pagesize=A4)
    em = ("Cloudnest Software Ltd", vat_ie()); f = fecha(); n = random.choice([1, 3, 5]); p = random.choice([12.0, 29.0, 49.0])
    base = r2(n * p); num = f"INV-{random.randint(10**5, 10**6 - 1)}"
    _texto(c, 40, H - 60, "cloudnest", "ArialB", 20, colors.HexColor("#5B3A8C")); _texto(c, W - 40, H - 60, "Invoice", "ArialB", 18, der=True)
    for i, s in enumerate([f"Invoice number {num}", f"Date of issue {fmt_f(f, True)}", f"Date due {fmt_f(f, True)}"]): _texto(c, 40, H - 95 - 14 * i, s, "Arial", 9)
    _texto(c, 40, H - 150, "Cloudnest Software Ltd, 2 Dockside Way, Dublin 2, Ireland", "Arial", 9); _texto(c, 40, H - 163, f"VAT {em[1]}", "Arial", 9)
    _texto(c, 320, H - 150, f"Bill to: {YO}", "Arial", 9); _texto(c, 320, H - 163, f"ES VAT ES{MI_NIF}", "Arial", 9)
    _texto(c, 40, H - 210, f"€{eur(base, True)} due {fmt_f(f, True)}", "ArialB", 16)
    y = H - 250
    for k, v in ((f"Team plan × {n} seats", base), ("Subtotal", base), ("VAT (0%) — reverse charge", 0.0), ("Total", base), ("Amount due", base)):
        _texto(c, 40, y, k, "Arial", 10); _texto(c, W - 40, y, f"€{eur(v, True)}", "Arial", 10, der=True); y -= 18
    _texto(c, 40, y - 10, "Reverse charge: VAT to be accounted for by the recipient (Art. 196 Directive 2006/112/EC).", "Arial", 8)
    c.save()
    anota(path.name, "gasto", num, f, em[1], MI_NIF, base, 0.0, 0.0, base)

def pdf_intracom(path):
    """Proveedor francés, entrega intracomunitaria exenta (gasto, IVA 0)."""
    W, H = A4; c = canvas.Canvas(str(path), pagesize=A4)
    em = ("Outillage Durand SARL", vat_fr()); f = fecha(); q = random.randint(2, 20); p = r2(random.uniform(15, 90)); base = r2(q * p)
    num = f"FA{random.randint(10000, 99999)}"
    c.setFillColor(colors.HexColor("#1F4E79")); c.rect(0, H - 8, W, 8, stroke=0, fill=1)
    _texto(c, 40, H - 60, "OUTILLAGE DURAND", "ArialB", 16, colors.HexColor("#1F4E79")); _texto(c, 40, H - 76, f"12 rue des Forges, 69007 Lyon · TVA {em[1]}", "Arial", 9)
    _texto(c, W - 40, H - 60, f"FACTURE N° {num}", "ArialB", 13, der=True); _texto(c, W - 40, H - 76, f"Date : {f.strftime('%d/%m/%Y')}", "Arial", 9, der=True)
    _texto(c, 40, H - 120, f"Client : {YO} — N° TVA ES{MI_NIF}", "Arial", 10)
    _texto(c, 40, H - 160, f"Clés dynamométriques × {q}   PU {eur(p)} €   Total HT {eur(base)} €", "Arial", 10)
    _texto(c, 40, H - 190, f"Total HT : {eur(base)} €     TVA 0 %     Total TTC : {eur(base)} €", "ArialB", 11)
    _texto(c, 40, H - 210, "Exonération de TVA, article 262 ter I du CGI — livraison intracommunautaire.", "Arial", 9)
    c.save()
    anota(path.name, "gasto", num, f, em[1], MI_NIF, base, 0.0, 0.0, base)

# ---------- fotos: talonario manuscrito, hoja a mano, ticket térmico, escaneo malo ----------
def _f(path, t): return ImageFont.truetype(path, t)
def mano(dr, xy, s, t=34, col=None):
    """Texto a bolígrafo: letra a letra con temblor de línea, tamaño y tinta."""
    col = col or random.choice([(20, 40, 140), (25, 25, 30), (30, 60, 160)]); f = random.choice(MANO); x, y = xy
    for ch in s:
        fo = _f(f, t + random.randint(-2, 2)); dr.text((x, y + random.randint(-2, 2)), ch, font=fo, fill=col)
        x += dr.textlength(ch, font=fo) + random.uniform(-.5, 1.2)
    return x

def foto(im, fondo=(70, 64, 58)):
    """Fotografía con el móvil: giro, perspectiva leve, sombra, desenfoque y JPEG."""
    im = im.rotate(random.uniform(-6, 6), expand=True, fillcolor=fondo, resample=Image.BICUBIC)
    w, h = im.size; dx = int(w * random.uniform(0, .05))
    im = im.transform((w, h), Image.QUAD, (dx, 0, 0, h, w, h, w - dx, 0), resample=Image.BICUBIC, fillcolor=fondo)
    sombra = Image.linear_gradient("L").resize((w, h)).rotate(random.choice([0, 90, 180, 270]))
    im = Image.composite(im, Image.blend(im, Image.new("RGB", im.size, (0, 0, 0)), .35), ImageOps.invert(sombra).point(lambda v: 255 if v > 90 else v + 140))
    return im.filter(ImageFilter.GaussianBlur(random.uniform(.4, 1.1)))

def talonario(path, d):
    """Talonario de facturas preimpreso (líneas y rótulos en azul o rojo, número de serie) rellenado a bolígrafo."""
    W, H = 1240, 1650; im = Image.new("RGB", (W, H), (250, 248, 240)); dr = ImageDraw.Draw(im)
    tinta = random.choice([(200, 30, 40), (30, 70, 160)]); FR, FRB = _f(str(FD / "arial.ttf"), 26), _f(str(FD / "arialbd.ttf"), 34)
    dr.text((60, 50), "FACTURA", font=FRB, fill=tinta); dr.text((W - 330, 50), "Nº", font=FRB, fill=tinta)
    d["numero"] = f"{random.randint(1, 9999):04d}"   # el número preimpreso del talonario (en rojo) es el de la factura
    dr.text((W - 270, 52), d["numero"], font=_f(str(FD / "arialbd.ttf"), 36), fill=(200, 20, 20))
    for i, rot in enumerate(["Fecha:", "Expedida por:", "NIF:", "Cliente:", "NIF cliente:", "Domicilio:"]):
        y = 140 + i * 62; dr.text((60, y), rot, font=FR, fill=tinta); dr.line((250, y + 34, W - 60, y + 34), fill=tinta, width=2)
    mano(dr, (270, 132), d["fecha"].strftime("%d/%m/%Y")); mano(dr, (270, 194), d["em"][0][:34]); mano(dr, (270, 256), d["em"][1])
    mano(dr, (270, 318), d["re"][0][:34]); mano(dr, (270, 380), d["re"][1]); mano(dr, (270, 442), random.choice(CALLES))
    dr.rectangle((60, 540, W - 60, 1180), outline=tinta, width=3); dr.line((60, 590, W - 60, 590), fill=tinta, width=2)
    for x, h in ((70, "CONCEPTO"), (760, "CANT."), (900, "PRECIO"), (1060, "IMPORTE")): dr.text((x, 550), h, font=FR, fill=tinta)
    for x in (740, 880, 1040): dr.line((x, 540, x, 1180), fill=tinta, width=2)
    y = 610
    for con_, q, p, t, imp in d["lineas"][:6]:
        mano(dr, (75, y), con_[:26], 30); mano(dr, (770, y), str(q), 30); mano(dr, (890, y), eur(p), 28); mano(dr, (1050, y), eur(imp), 28); y += 88
    yy = 1210
    for k, v in (("Base imponible", eur(d["base"])), (f"IVA {list(d['bases'])[0]} %", eur(d["iva"])),
                 *([(f"Ret. IRPF {int(d['irpf_pct'] * 100)} %", "-" + eur(d["irpf"]))] if d["irpf"] else []), ("TOTAL €", eur(d["total"]))):
        dr.text((700, yy), k, font=FR, fill=tinta); dr.line((900, yy + 34, W - 60, yy + 34), fill=tinta, width=2); mano(dr, (930, yy - 8), v, 34); yy += 62
    im = foto(im)
    im.convert("RGB").save(path, quality=random.randint(62, 80))

def hoja_mano(path, d):
    """Hoja de libreta con la factura escrita entera a mano (pequeño autónomo)."""
    W, H = 1240, 1650; im = Image.new("RGB", (W, H), (252, 252, 246)); dr = ImageDraw.Draw(im)
    for y in range(120, H, 56): dr.line((0, y, W, y), fill=(170, 200, 230), width=2)
    dr.line((110, 0, 110, H), fill=(230, 120, 120), width=3)
    y = 66; t = 36
    for s in ([f"FACTURA nº {d['numero']}", f"Fecha {d['fecha'].strftime('%d-%m-%y')}", f"{d['em'][0]}", f"NIF {d['em'][1]}", "",
               f"Para: {d['re'][0]}", f"NIF/CIF: {d['re'][1]}", ""] + [f"- {l_[0]} ({l_[1]} x {eur(l_[2])}) = {eur(l_[4])} €" for l_ in d["lineas"][:4]]
              + ["", f"Base: {eur(d['base'])} €", f"IVA {list(d['bases'])[0]}%: {eur(d['iva'])} €"] + ([f"IRPF -{int(d['irpf_pct'] * 100)}%: -{eur(d['irpf'])} €"] if d["irpf"] else [])
              + [f"TOTAL: {eur(d['total'])} €"]):
        if s: mano(dr, (140, y), s, t)
        y += 56
    foto(im).convert("RGB").save(path, quality=random.randint(60, 78))

def ticket(path):
    """Ticket térmico arrugado y desvaído (factura simplificada, sin el NIF del cliente): va a revisión."""
    em = (random.choice(["Bar Restaurante La Plaza SL", "Gasolinera Ribera Norte SL", "Supermercados Hnos. Gil SL"]), cif())
    f = fecha(); W = 520; lineas = [(random.choice(["Menú del día", "Café con leche", "Gasóleo A", "Agua 1,5 L", "Bocadillo"]), r2(random.uniform(1.2, 48))) for _ in range(random.randint(2, 6))]
    total = r2(sum(p for _, p in lineas)); t = 10 if "Gasolinera" not in em[0] else 21; base = r2(total / (1 + t / 100)); iva = r2(total - base)
    num = f"T{random.randint(1, 9)}/{random.randint(100000, 999999)}"
    txt = [em[0], f"CIF {em[1]}", random.choice(CALLES), f"FACTURA SIMPLIFICADA {num}", f"{f.strftime('%d/%m/%Y')} {random.randint(8, 22)}:{random.randint(10, 59)}", "-" * 30]
    txt += [f"{n[:18]:<18}{eur(p):>10}" for n, p in lineas] + ["-" * 30, f"{'TOTAL':<18}{eur(total):>10}", f"Base {t}%: {eur(base)}  Cuota: {eur(iva)}", "", "GRACIAS POR SU VISITA"]
    H = 120 + 46 * len(txt); im = Image.new("RGB", (W, H), (245, 243, 236)); dr = ImageDraw.Draw(im); fo = _f(str(FD / "consola.ttf"), 26)
    for i, s in enumerate(txt): dr.text((24, 50 + 46 * i), s, font=fo, fill=(random.randint(60, 110),) * 3)
    ruido = Image.effect_noise((W, H), 28).convert("RGB"); im = Image.blend(im, ruido, .12)
    lienzo = Image.new("RGB", (W + 360, H + 300), (120, 98, 76)); lienzo.paste(im, (180, 150))
    foto(lienzo, (120, 98, 76)).convert("RGB").save(path, quality=random.randint(55, 72))
    anota(path.name, "revisar", num, f, em[1], "", base, iva, 0.0, total)

def escaneo(path, d):
    """Escaneo malo de una factura clásica: gris, poco contraste, torcido, motas y compresión fuerte."""
    tmp = path.with_suffix(".tmp.pdf"); pdf_color(tmp, d, "word")
    import pypdfium2 as pdfium
    im = pdfium.PdfDocument(str(tmp))[0].render(scale=1.4).to_pil().convert("L"); tmp.unlink()
    im = im.point(lambda v: 60 + v * 0.62).rotate(random.uniform(-2.5, 2.5), expand=True, fillcolor=255)
    im = Image.blend(im.convert("RGB"), Image.effect_noise(im.size, 60).convert("RGB"), .18).filter(ImageFilter.GaussianBlur(.6))
    im.save(path, quality=38)

# ---------- el lote ----------
k = 0
def nombre(base, ext): global k; k += 1; return OUT / f"real_{k:02d}_{base}.{ext}"
for estilo in ("moderna", "minimal", "excel", "word"):
    for kind in ("ingreso", "gasto"):
        d = doc(kind); p = nombre(f"{estilo}_{kind}", "pdf"); pdf_color(p, d, estilo); anota_doc(p.name, d)
casos = [("multiiva", dict(tipos=(21, 10, 4), n=6)), ("irpf15", dict(kind="ingreso", irpf=.15)), ("irpf7", dict(kind="ingreso", irpf=.07)),
         ("descuento_portes", dict(desc=.1, portes=12.5)), ("recargo_equiv", dict(kind="gasto", re_eq=True)),
         ("rectificativa", dict(negativo=True, n=2)), ("muchas_lineas", dict(n=14))]
for base_, kw in casos:
    d = doc(**kw); p = nombre(base_, "pdf"); pdf_color(p, d, random.choice(["moderna", "minimal", "excel"])); anota_doc(p.name, d)
pdf_luz(nombre("factura_luz", "pdf")); pdf_saas(nombre("saas_ingles_inversion", "pdf")); pdf_intracom(nombre("intracomunitaria_fr", "pdf"))
for kind, kw in (("gasto", {}), ("ingreso", {}), ("gasto", {"irpf": .15}), ("ingreso", {"tipos": (10,)})):
    d = doc(kind, **{"n": random.randint(1, 4), **kw}); p = nombre(f"talonario_mano_{kind}", "jpg"); talonario(p, d); anota_doc(p.name, d)
for kind in ("ingreso", "gasto"):
    d = doc(kind, n=random.randint(1, 3)); p = nombre(f"libreta_mano_{kind}", "jpg"); hoja_mano(p, d); anota_doc(p.name, d)
for _ in range(3): ticket(nombre("ticket_termico_foto", "jpg"))
for kind in ("gasto", "ingreso"):
    d = doc(kind); p = nombre(f"escaneo_malo_{kind}", "jpg"); escaneo(p, d); anota_doc(p.name, d)
with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"]); w.writerows(rows)
print(f"{len(rows)} documentos en {OUT}")
