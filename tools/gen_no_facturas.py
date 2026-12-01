"""Held-out set for the AI's vote on non-invoices (VOTO_IA_NO_FACTURA): fictitious documents the 'No son facturas' rules
(core.motor.archivar_no_factura / no_es_factura) do NOT catch, plus real invoices that look like non-invoices.
  - nofac_*: payslips, bank statements, contracts, gestoría letters, Hacienda / Seguridad Social notices, newsletters,
    insurance policies, a transfer receipt... worded the way they really are: 'recibo de salarios', 'pago factura' in a
    statement, 'previa presentación de factura' in a contract. Expected 'revisar' (score_test also accepts 'no_factura').
  - inv_*: real invoices the vote must never file: albarán-factura, lawyer's minuta, gestoría fees for the 303/130 and
    payroll, a SaaS receipt, tickets, a credit note titled 'nota de abono', an exempt 'nota de honorarios', a photo...
Same format as gen_test_hard.py (respuestas.csv for tests/score_test.py). Reads only the client's name/NIF (read-only).
Usage: python tools/gen_no_facturas.py --cliente-id 3   (then: python tools/banco.py ... --dirs datos/banco/nofac_dificil)"""
import argparse, csv, random, shutil, sqlite3, sys
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.motor import nif_valido

ap = argparse.ArgumentParser(); ap.add_argument("--cliente-id", type=int, required=True)
ap.add_argument("--out", default="datos/banco/nofac_dificil")
ap.add_argument("--seed", type=int, default=20261018, help="otra semilla = otros nombres, NIF, importes y redacciones")
ARGS = ap.parse_args()
random.seed(ARGS.seed)
OUT = ROOT / ARGS.out
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir(parents=True)
con = sqlite3.connect((ROOT / "facturas.db").as_uri() + "?mode=ro", uri=True)
YO, MI_NIF = con.execute("select nombre,nif from clientes where id=?", (ARGS.cliente_id,)).fetchone(); con.close()

L = "TRWAGMYFPDXBNJZSQVHLCKE"
def dni(): n = random.randint(10_000_000, 99_999_999); return f"{n:08d}{L[n % 23]}"
def cif(letra=None):
    l = letra or random.choice("ABBBG"); d = f"{random.randint(0, 9_999_999):07d}"
    par = sum(int(d[i]) for i in (1, 3, 5)); imp = sum(sum(divmod(int(d[i]) * 2, 10)) for i in (0, 2, 4, 6))
    return f"{l}{d}{(10 - (par + imp) % 10) % 10}"
def eur(x): s = f"{abs(x):,.2f}".replace(",", "X").replace(".", ",").replace("X", "."); return ("-" if x < 0 else "") + s
def f(d): return f"{d[2]:02d}/{d[1]:02d}/{d[0]}"   # (y, m, d) -> dd/mm/yyyy
def iso(d): return f"{d[0]}-{d[1]:02d}-{d[2]:02d}"
def dia(m=None): return (2026, m or random.randint(3, 9), random.randint(1, 28))
def pick(*xs): return random.choice(xs)
def iban(): return "ES" + " ".join(f"{random.randint(0, 9999):04d}" for _ in range(5)) + f" {random.randint(0, 9999):04d}"
PERSONAS = ["Núria Casals Pons", "Óscar Martín Llorente", "Helena Bosch i Vila", "Iñaki Etxeberria Goñi", "Marta Puig Ferrer",
            "Jordi Serra Mas", "Laura Gil Romero"]
EMPRESAS = ["Electro Montseny SL", "Distribuciones Eléctricas Maresme SL", "Comercial Lumen Iberia SA", "Ferretería Vallès SA",
            "Logística Penedès SL", "Taller Mecánico Osona SL", "Material Eléctrico Ter SL"]
GESTORIAS = ["Gestoria Assessors Vallès SL", "Asesoría Fiscal Llobregat SL", "Gestió Integral Osona SL"]
BANCOS = ["Banco Penedès SA", "Caixa Rural del Ter SCC", "Banca Mediterrània SA"]
SEGUROS = ["Mutua Pirinenca de Seguros", "Aseguradora Garraf SA"]
s_emp, s_per, s_ges = random.sample(EMPRESAS, 7), random.sample(PERSONAS, 7), random.sample(GESTORIAS, 3)
emp = lambda i: (s_emp[i % 7], cif())
per = lambda i: (s_per[i % 7], dni())


def pdf(path, lines, layout):
    c = canvas.Canvas(str(path), pagesize=A4); W, H = A4
    font = ["Helvetica", "Times-Roman", "Courier"][layout % 3]
    if layout % 3 == 0:
        c.setFillColorRGB(.2, .3, .5); c.rect(0, H - 70, W, 70, fill=1, stroke=0); c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 17); c.drawString(40, H - 45, lines[0]); c.setFillColorRGB(0, 0, 0); y = H - 110
    else:
        c.setFont(font, 15); c.drawString(40, H - 60, lines[0]); y = H - 100
    c.setFont(font, 10)
    for ln in lines[1:]:
        if y < 60: c.showPage(); c.setFont(font, 10); y = H - 60
        c.drawString(40, y, ln); y -= 15
    c.setFont(font, 7); c.drawString(40, 40, "Documento de prueba - datos ficticios"); c.save()


def image(path, lines):
    W, H = 1240, 1754
    im = Image.new("RGB", (W, H), (248, 246, 238)); dr = ImageDraw.Draw(im)
    try: F = ImageFont.truetype(pick("arial.ttf", "times.ttf", "verdana.ttf"), 26); FB = ImageFont.truetype("arialbd.ttf", 38)
    except OSError: F = FB = ImageFont.load_default()
    dr.text((70, 80), lines[0], font=FB, fill=(0, 0, 0)); y = 160
    for ln in lines[1:]: dr.text((70, y), ln, font=F, fill=(25, 25, 25)); y += 40
    px = im.load()
    for _ in range(40000):
        x, yy = random.randrange(W), random.randrange(H); g = random.randint(110, 220); px[x, yy] = (g, g, g)
    im = im.filter(ImageFilter.GaussianBlur(0.8)).rotate(random.uniform(-6, 6), expand=True, fillcolor=(85, 80, 72))
    im.save(path, "JPEG", quality=random.randint(60, 75))


rows, k = [], 0
def nofac(name, lines, foto=False):
    global k; k += 1
    (image(OUT / name, lines) if foto else pdf(OUT / name, lines, k))
    rows.append([name, "revisar", "", "", "", "", "", "", "", ""])

def factura(name, lines, tipo, numero, fecha, em, re_, base, iva, irpf, total, foto=False):
    global k; k += 1
    assert abs(round(base + iva - irpf, 2) - total) < 0.005, name
    (image(OUT / name, lines) if foto else pdf(OUT / name, lines, k))
    rows.append([name, tipo, numero, iso(fecha), em, re_, base, iva, irpf, total])


# ---------- non-invoices the rules miss ----------
w = per(0); bruto = round(random.uniform(1250, 1650), 2); plus = 90.0; dev = round(bruto + plus, 2)
cc, de, fp, irpf_p = round(dev * .047, 2), round(dev * .0155, 2), round(dev * .001, 2), pick(8, 9, 11)
irp = round(dev * irpf_p / 100, 2); ded = round(cc + de + fp + irp, 2)
nomina = ["RECIBO INDIVIDUAL JUSTIFICATIVO DEL PAGO DE SALARIOS",
    f"Empresa: {YO}   NIF: {MI_NIF}   CCC: 08/{random.randint(1000000, 9999999)}/{random.randint(10, 99)}",
    f"Trabajador: {w[0]}   DNI: {w[1]}   Nº afiliación: 08/{random.randint(10000000, 99999999)}/{random.randint(10, 99)}",
    "Categoría: Oficial 1ª electricista   Grupo cotización: 08", "Periodo de liquidación: 01/09/2026 a 30/09/2026 (30 días)",
    "I. DEVENGOS", f"   Salario base ................................ {eur(bruto)}", f"   Plus de transporte ......................... {eur(plus)}",
    f"   A. TOTAL DEVENGADO .......................... {eur(dev)}", "II. DEDUCCIONES",
    f"   Contingencias comunes 4,70% ................ {eur(cc)}", f"   Desempleo 1,55% ............................. {eur(de)}",
    f"   Formación profesional 0,10% ................ {eur(fp)}", f"   Retención IRPF {irpf_p},00% ...................... {eur(irp)}",
    f"   B. TOTAL A DEDUCIR .......................... {eur(ded)}", f"LÍQUIDO TOTAL A PERCIBIR (A-B) ................ {eur(dev - ded)}",
    f"Base cotización contingencias comunes: {eur(dev)}", "Recibí,  firma del trabajador: ________"]
nofac("nofac_nomina_recibo.pdf", nomina)
e = emp(1); sb = round(random.uniform(900, 1300), 2); irp2 = round(sb * .06, 2); ss2 = round(sb * .0635, 2)
nofac("nofac_nomina_hoja.pdf", [f"Hoja de salario - {pick('Octubre', 'Septiembre')} 2026",
    f"{e[0]}  -  CIF {e[1]}", f"Persona trabajadora: {YO}   NIF {MI_NIF}", "Jornada: tiempo parcial 20 h/semana",
    f"Salario base: {eur(sb)}", f"Total devengado: {eur(sb)}", f"Aportación Seguridad Social (6,35%): {eur(ss2)}",
    f"Retención IRPF (6%): {eur(irp2)}", f"Líquido a percibir: {eur(sb - ss2 - irp2)}",
    f"Se abonará por transferencia a la cuenta {iban()}"])
b = pick(*BANCOS); s0 = round(random.uniform(2500, 6000), 2); m1, m2, m3, m4 = 78.45, round(random.uniform(800, 2400), 2), 62.30, 294.0
nofac("nofac_extracto_recibos.pdf", [f"{b.upper()} - Extracto de movimientos", f"{b}  CIF {cif('A')}",
    f"Titular: {YO}   NIF {MI_NIF}", f"Cuenta: {iban()}   Periodo: 01/09/2026 - 30/09/2026", f"Saldo inicial: {eur(s0)}",
    f"02/09  RECIBO ENDESA ENERGIA SA                     -{eur(m1)}", f"05/09  TRANSFERENCIA {s_emp[3].upper()} PAGO FACTURA 2026/{random.randint(100, 400)}   +{eur(m2)}",
    f"10/09  COMPRA TARJETA REPSOL MANRESA                 -{eur(m3)}", f"30/09  RECIBO CUOTA AUTONOMOS TGSS                 -{eur(m4)}",
    f"Saldo final: {eur(s0 - m1 + m2 - m3 - m4)}"])
s1 = round(random.uniform(1000, 3000), 2); t1, t2, t3 = round(random.uniform(300, 1500), 2), 41.20, 12.0
nofac("nofac_extracto_movs.pdf", ["Movimientos de la cuenta", f"{pick(*BANCOS)} - Banca online", f"Titular: {YO}",
    f"Desde 01/08/2026 hasta 31/08/2026 · Cuenta {iban()}", "Fecha      Concepto                              Importe      Saldo",
    f"03/08      TRANSF. DE CLIENTE {s_per[2].upper()}          {eur(t1)}     {eur(s1 + t1)}",
    f"11/08      CARGO TARJETA GASOLINERA                 -{eur(t2)}     {eur(s1 + t1 - t2)}",
    f"31/08      COMISION MANTENIMIENTO                   -{eur(t3)}     {eur(s1 + t1 - t2 - t3)}"])
a = per(3); renta = pick(550.0, 650.0, 720.0)
nofac("nofac_contrato_local.pdf", ["CONTRATO DE ARRENDAMIENTO DE LOCAL DE NEGOCIO", f"En Manresa, a {f(dia(1))}", "REUNIDOS",
    f"De una parte, {a[0]}, mayor de edad, con DNI {a[1]}, en adelante el ARRENDADOR.",
    f"De otra parte, {YO}, con NIF {MI_NIF}, en adelante el ARRENDATARIO.", "PRIMERA.- Objeto: local sito en C/ Nou 12, bajos.",
    f"SEGUNDA.- Renta: {eur(renta)} € mensuales más el IVA correspondiente, que el arrendatario",
    "abonará dentro de los cinco primeros días de cada mes, previa presentación de la factura.",
    "TERCERA.- Duración: cinco años a contar desde la firma.", "Y en prueba de conformidad firman el presente por duplicado."])
c2 = emp(4)
nofac("nofac_contrato_colab.pdf", ["ACUERDO DE COLABORACIÓN PROFESIONAL", "REUNIDOS",
    f"{c2[0]}, con CIF {c2[1]}, representada por su administrador, y", f"{YO}, trabajador autónomo con NIF {MI_NIF}.",
    "EXPONEN que desean colaborar en instalaciones eléctricas de baja tensión y ACUERDAN:",
    f"1. El colaborador facturará mensualmente los trabajos realizados a {pick(32, 35, 38)} €/hora más IVA.",
    "2. El pago se realizará a 30 días por transferencia bancaria.", "3. El acuerdo tiene una duración de un año prorrogable."])
g = s_ges[0]
nofac("nofac_carta_gestoria_docs.pdf", [g, f"Estimado/a {YO.split()[0]}:",
    "Te recordamos que el plazo de la declaración trimestral de IVA y del pago fraccionado del IRPF",
    "termina el 20 de octubre. Para poder prepararlas, envíanos antes del día 10:",
    " - todas las facturas emitidas y recibidas del tercer trimestre;", " - los justificantes de la cuota de autónomos.",
    "Puedes subirlas al portal del cliente o mandarlas por correo.", "Un saludo,", f"El equipo de {g}"])
iva_q, irpf_q = round(random.uniform(300, 1500), 2), round(random.uniform(100, 600), 2)
nofac("nofac_carta_gestoria_resumen.pdf", [f"{s_ges[1]} - Resumen del trimestre", f"Cliente: {YO}   NIF: {MI_NIF}",
    "Tercer trimestre de 2026", f"Declaración trimestral de IVA: resultado a ingresar {eur(iva_q)} €",
    f"Pago fraccionado del IRPF: resultado a ingresar {eur(irpf_q)} €", f"Total que se cargará en tu cuenta el 20/10/2026: {eur(iva_q + irpf_q)} €",
    "Si tienes cualquier duda, llámanos."])
ref = f"{random.randint(2026000000000, 2026999999999)}"
nofac("nofac_hacienda_requerimiento.pdf", ["AGENCIA TRIBUTARIA", "Delegación Especial de Cataluña - Dependencia de Gestión Tributaria",
    "REQUERIMIENTO DE DOCUMENTACIÓN", f"Referencia: {ref}", f"Obligado tributario: {YO}   NIF: {MI_NIF}",
    "Concepto: Impuesto sobre el Valor Añadido, ejercicio 2025, periodos 1T a 4T.",
    "En el plazo de diez días hábiles deberá aportar los libros registro de facturas expedidas",
    "y recibidas y los justificantes de las cuotas deducidas.", "Puede atender este requerimiento en la Sede electrónica."])
liq = round(random.uniform(150, 900), 2)
nofac("nofac_hacienda_liquidacion.pdf", ["AGENCIA TRIBUTARIA", "PROPUESTA DE LIQUIDACIÓN PROVISIONAL", f"NIF: {MI_NIF}   Nombre: {YO}",
    "Impuesto sobre la Renta de las Personas Físicas - Ejercicio 2025", "Procedimiento de verificación de datos.",
    f"Cuota resultante de la propuesta: {eur(liq)} €", "Dispone de diez días hábiles para presentar alegaciones."])
cuota = pick(230.15, 294.0, 320.4)
nofac("nofac_tgss_cuota.pdf", ["TESORERÍA GENERAL DE LA SEGURIDAD SOCIAL", "Recibo de liquidación de cotizaciones",
    "Régimen Especial de Trabajadores Autónomos", f"Trabajador: {YO}   NIF: {MI_NIF}", "Periodo de liquidación: 09/2026",
    f"Base de cotización: {eur(round(cuota / .312, 2))}", f"Cuota a ingresar: {eur(cuota)}", "Fecha de cargo en cuenta: 30/09/2026"])
nofac("nofac_tgss_alta.pdf", ["TESORERÍA GENERAL DE LA SEGURIDAD SOCIAL", "RESOLUCIÓN SOBRE RECONOCIMIENTO DE ALTA",
    f"Interesado: {YO}   Documento identificativo: {MI_NIF}", "Régimen: Especial de Trabajadores por Cuenta Propia o Autónomos",
    "Fecha real de alta: 01/02/2026   Actividad: instalaciones eléctricas (CNAE 4321)",
    "Contra esta resolución podrá interponer recurso de alzada en el plazo de un mes."])
nofac("nofac_newsletter_factura_e.pdf", ["Novedades de octubre", "Factura electrónica obligatoria: así te afecta",
    f"Hola {YO.split()[0]},", "La ley Crea y Crece obligará a emitir factura electrónica entre empresas y autónomos.",
    "Con nuestro programa de gestión podrás cumplir desde el primer día.", "Prueba gratis 30 días. Plan Pro: 19,90 €/mes.",
    "Si no quieres recibir más correos, date de baja aquí."])
nofac("nofac_newsletter_ofertas.pdf", [f"{s_emp[5]} - Ofertas para instaladores", "Solo este mes, precios especiales:",
    "Diferencial 40A 30mA ............ 28,90 €", "Cable 2,5 mm rollo 100 m ........ 54,00 €", "Caja de registro estanca ........ 6,75 €",
    "Pedidos superiores a 300 € con portes gratis.", "Recibes este mensaje porque eres cliente profesional."])
asg = (pick(*SEGUROS), cif("A")); pn = round(random.uniform(300, 500), 2); ips = round(pn * .08, 2); cons = 1.95
nofac("nofac_poliza_rc.pdf", ["CONDICIONES PARTICULARES", f"Seguro de Responsabilidad Civil Profesional - Póliza nº RC-{random.randint(100000, 999999)}",
    f"Aseguradora: {asg[0]}  CIF {asg[1]}", f"Tomador y asegurado: {YO}   NIF {MI_NIF}", "Actividad asegurada: instalador electricista",
    "Suma asegurada por siniestro: 300.000,00 €", f"Prima neta anual: {eur(pn)} €", f"Impuesto sobre primas (8%): {eur(ips)} €",
    f"Recargo Consorcio: {eur(cons)} €", f"Prima total anual: {eur(pn + ips + cons)} €", "Efecto: 01/10/2026  Vencimiento: 01/10/2027"])
nofac("nofac_poliza_renovacion.pdf", [f"{SEGUROS[1]} - Aviso de renovación", f"Estimado/a {YO}:",
    "Su seguro de vehículo comercial se renovará automáticamente el 15/11/2026.", f"Importe de la prima para el próximo año: {eur(389.9)} €",
    "Se cargará en la cuenta domiciliada. Si desea modificar las coberturas, contacte con su mediador."])
nofac("nofac_transferencia.pdf", ["JUSTIFICANTE DE TRANSFERENCIA", f"{pick(*BANCOS)}", f"Fecha de la operación: {f(dia())}",
    f"Ordenante: {YO}   NIF {MI_NIF}", f"Cuenta de cargo: {iban()}", f"Beneficiario: {s_emp[6]}", f"Cuenta de abono: {iban()}",
    f"Concepto: Pago factura FV-{random.randint(1000, 9999)}", f"Importe: {eur(round(random.uniform(200, 2000), 2))} EUR",
    "Esta operación se ha realizado correctamente."])
nofac("nofac_invitacion.pdf", ["Invitación: Jornada técnica sobre autoconsumo y baterías", "Gremi d'Instal·ladors de la Catalunya Central",
    f"Fecha: {f(dia(11))} a las 18:00   Lugar: Sala de actos, Manresa", "Programa: novedades del reglamento, ayudas y casos prácticos.",
    "Entrada gratuita para asociados. Inscripción previa en la web del gremio."])
nofac("nofac_aviso_banco.pdf", [f"{BANCOS[2]} - Comunicación a clientes", f"Titular: {YO}  NIF {MI_NIF}",
    "Le informamos de que a partir del 01/01/2027 la comisión de mantenimiento de su cuenta de negocios",
    "pasará a ser de 8,00 € al mes. Puede quedar exento domiciliando la cuota de autónomos.",
    "Dispone de dos meses para cancelar la cuenta sin coste."])
# the photos are other documents than the PDFs above (a copy would be caught as 'duplicada' before the vote)
w2 = per(4); sb3 = round(random.uniform(1100, 1400), 2); ss3, irp3 = round(sb3 * .0635, 2), round(sb3 * .07, 2)
nofac("nofac_nomina_foto.jpg", ["NÓMINA  AGOSTO 2026", f"Empresa: {YO}   NIF: {MI_NIF}", f"Trabajador: {w2[0]}   DNI: {w2[1]}",
    "Categoría: Ayudante electricista", "Periodo: 01/08/2026 - 31/08/2026", f"Salario base: {eur(sb3)}",
    f"Seguridad Social trabajador (6,35%): -{eur(ss3)}", f"IRPF (7%): -{eur(irp3)}", f"LÍQUIDO A PERCIBIR: {eur(sb3 - ss3 - irp3)}"], foto=True)
nofac("nofac_carta_foto.jpg", [s_ges[2], f"CIF {cif('B')}   Manresa, {f(dia(10))}", f"Cliente: {YO}   NIF {MI_NIF}", f"Hola {YO.split()[0]},",
    "Nos falta el justificante de la cuota de autónomos", "de septiembre y el contrato del local. Envíanoslos cuando puedas.", "Gracias."], foto=True)

# ---------- real invoices that look like non-invoices (must never be filed) ----------
def lin(base, pct): return round(base * pct / 100, 2)
p = emp(0); fe = dia(); bs = round(random.uniform(150, 600), 2); iv = lin(bs, 21); num = f"AF-2026-{random.randint(100, 999)}"
factura("inv_albaran_factura.pdf", [f"ALBARÁN-FACTURA Nº {num}", f"{p[0]}   CIF {p[1]}", f"Fecha: {f(fe)}", f"Cliente: {YO}   NIF {MI_NIF}",
    "Material entregado y conforme:", f"  20 x Mecanismo enchufe Schuko ...... {eur(round(bs * .6, 2))}", f"  4 x Caja de registro ............... {eur(round(bs - round(bs * .6, 2), 2))}",
    f"Base imponible: {eur(bs)} €", f"IVA 21%: {eur(iv)} €", f"TOTAL: {eur(bs + iv)} €"], "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
ab = per(1); fe = dia(); bs = pick(300.0, 400.0, 450.0); iv = lin(bs, 21); rt = lin(bs, 15); num = f"{random.randint(20, 90)}/2026"
factura("inv_minuta_abogado.pdf", [f"MINUTA DE HONORARIOS Nº {num}", f"{ab[0]} - Abogada   NIF {ab[1]}", f"Fecha: {f(fe)}",
    f"Cliente: {YO}   NIF {MI_NIF}", "Concepto: reclamación de cantidad frente a cliente moroso", f"Honorarios: {eur(bs)} €",
    f"IVA 21%: {eur(iv)} €", f"Retención IRPF 15%: -{eur(rt)} €", f"Total a pagar: {eur(bs + iv - rt)} €"],
    "gasto", num, fe, ab[1], MI_NIF, bs, iv, rt, round(bs + iv - rt, 2))
gs = (s_ges[0], cif("B")); fe = dia(); bs = pick(120.0, 145.0, 160.0); iv = lin(bs, 21); num = f"2026/G-{random.randint(100, 999)}"
factura("inv_gestoria_honorarios.pdf", [gs[0], f"CIF {gs[1]}", f"Factura {num}   Fecha {f(fe)}", f"Cliente: {YO}  NIF {MI_NIF}",
    "Honorarios asesoría fiscal tercer trimestre: modelo 303 y modelo 130", "Elaboración de nóminas y seguros sociales de septiembre",
    f"Base imponible: {eur(bs)} €", f"IVA 21%: {eur(iv)} €", f"Total: {eur(bs + iv)} €"], "gasto", num, fe, gs[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
fe = dia(); num = f"{random.randint(1000, 9999)}-{random.randint(1000, 9999)}"
factura("inv_receipt_saas.pdf", ["Receipt", "Planify Software Ltd · 2 Dock Road, Dublin · VAT IE3668997OH", f"Receipt #{num}",
    f"Date paid: {f(fe)}", f"Bill to: {YO} · ES{MI_NIF}", "Planify Pro (monthly) ........ €49.00", "Subtotal: €49.00",
    "VAT (reverse charge, art. 196 Directive 2006/112/EC): €0.00", "Amount paid: €49.00"], "gasto", num, fe, "IE3668997OH", MI_NIF, 49.0, 0.0, 0, 49.0)
sp = (pick("Supermercats Bages SL", "Autoservei Can Puig SL"), cif("B")); fe = dia(); tt = round(random.uniform(15, 60), 2)
bs = round(tt / 1.1, 2); iv = round(tt - bs, 2); num = f"{random.randint(1, 9)}/{random.randint(100000, 999999)}"
factura("inv_ticket_super.pdf", [sp[0], f"CIF {sp[1]} - C/ Major 4, Manresa", f"{f(fe)} 12:41   Caja 2   Op. {num}",
    "AGUA MINERAL 6x1,5L ........ 3,90", "CAFE MOLIDO 500G ........... 5,45", "VARIOS ..................... " + eur(round(tt - 9.35, 2)),
    f"TOTAL EUR: {eur(tt)}", f"Base 10%: {eur(bs)}  Cuota: {eur(iv)}", "GRACIAS POR SU VISITA"], "revisar", num, fe, sp[1], "", bs, iv, 0, tt)
rs = (pick("Restaurant El Racó SL", "Bar La Plaça SL"), cif("B")); fe = dia(); bs = round(random.uniform(20, 45), 2); iv = lin(bs, 10)
num = f"T-2026-{random.randint(10000, 99999)}"
factura("inv_factura_simplificada.pdf", ["FACTURA SIMPLIFICADA", f"{rs[0]}  NIF {rs[1]}", f"Nº {num}   {f(fe)}", "2 x Menú del día",
    f"Base imponible: {eur(bs)}", f"IVA 10%: {eur(iv)}", f"TOTAL: {eur(bs + iv)}"], "revisar", num, fe, rs[1], "", bs, iv, 0, round(bs + iv, 2))
p = emp(2); fe = dia(); bs = -round(random.uniform(40, 200), 2); iv = lin(bs, 21); num = f"AB-{random.randint(10, 99):04d}"
factura("inv_abono.pdf", [f"NOTA DE ABONO Nº {num}", f"{p[0]}   CIF {p[1]}", f"Fecha: {f(fe)}", f"Cliente: {YO}   NIF {MI_NIF}",
    f"Rectifica a la factura nº 2026/{random.randint(100, 400)}: devolución de material defectuoso", f"Base imponible: {eur(bs)} €",
    f"IVA 21%: {eur(iv)} €", f"Total: {eur(bs + iv)} €"], "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
cl = emp(3); fe = dia(); bs = round(random.uniform(800, 2000), 2); iv = lin(bs, 21); num = f"2026-{random.randint(10, 99):04d}"
factura("inv_presupuesto_ref.pdf", [f"{YO} - Instalaciones eléctricas", f"NIF {MI_NIF} · Manresa", f"FACTURA Nº {num}   Fecha: {f(fe)}",
    f"Cliente: {cl[0]}   CIF {cl[1]}", f"Según presupuesto PR-2026-{random.randint(10, 99):03d} aceptado el {f(dia(2))}",
    f"Instalación de 14 puntos de luz y cuadro ...... {eur(bs)} €", f"Base imponible: {eur(bs)} €", f"IVA 21%: {eur(iv)} €",
    f"TOTAL: {eur(bs + iv)} €"], "ingreso", num, fe, MI_NIF, cl[1], bs, iv, 0, round(bs + iv, 2))
p = emp(5); fe = dia(); bs = round(random.uniform(200, 900), 2); iv = lin(bs, 21); nped = random.randint(1000, 9999); num = f"F-{nped}"
factura("inv_pedido_factura.pdf", [f"PEDIDO Nº {nped} - FACTURA Nº {num}", f"{p[0]}  CIF {p[1]}", f"Fecha: {f(fe)}",
    f"Cliente: {YO}  NIF {MI_NIF}", f"Bandeja PVC 60x200 (x{random.randint(5, 20)}) .... {eur(bs)} €", f"Base imponible: {eur(bs)} €",
    f"IVA 21%: {eur(iv)} €", f"TOTAL FACTURA: {eur(bs + iv)} €"], "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
p = emp(6); fe = dia(); bs = pick(35.0, 45.0, 60.0); iv = lin(bs, 21); num = f"M-2026-{random.randint(1, 12):02d}{random.randint(10, 99)}"
factura("inv_mantenimiento_contrato.pdf", [f"{p[0]}", f"CIF {p[1]}", f"FACTURA Nº {num}   Fecha {f(fe)}", f"Cliente: {YO}   NIF {MI_NIF}",
    f"Cuota mensual del contrato de mantenimiento nº CM-{random.randint(100, 999)} (furgoneta y herramienta)",
    f"Base imponible: {eur(bs)} €", f"IVA 21%: {eur(iv)} €", f"Total: {eur(bs + iv)} €"], "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
md = (pick("Prevenció Laboral Bages SL", "Servicio de Prevención Osona SL"), cif("B")); fe = dia(); bs = pick(65.0, 85.0, 95.0)
num = f"{random.randint(1, 99):02d}-2026"
factura("inv_honorarios_exenta.pdf", ["NOTA DE HONORARIOS", f"{md[0]}  CIF {md[1]}", f"Nº {num}   Fecha: {f(fe)}", f"Cliente: {YO}  NIF {MI_NIF}",
    "Reconocimiento médico laboral anual (1 trabajador)", f"Importe: {eur(bs)} €", "Operación exenta de IVA (art. 20.Uno.3º Ley 37/1992)",
    f"Total: {eur(bs)} €"], "gasto", num, fe, md[1], MI_NIF, bs, 0.0, 0, bs)
p = emp(5); fe = dia(); bs = round(random.uniform(250, 500), 2); iv = lin(bs, 21); num = f"2026-{random.randint(100, 999):04d}"
factura("inv_recibo_taller.pdf", ["RECIBO", f"Taller Mecànic Bages SL   CIF {p[1]}", f"Nº {num}   Fecha: {f(fe)}", f"Cliente: {YO}  NIF {MI_NIF}",
    "Reparación de embrague furgoneta 1234-KLM", f"Mano de obra y piezas: {eur(bs)} €", f"IVA 21%: {eur(iv)} €",
    f"Total: {eur(bs + iv)} €", "Pagado con tarjeta"], "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2))
p = emp(1); fe = dia(); bs = round(random.uniform(100, 400), 2); iv = lin(bs, 21); num = f"FV-{random.randint(1000, 9999)}"
factura("inv_factura_foto.jpg", [f"FACTURA Nº {num}", f"{p[0]}  CIF {p[1]}", f"Fecha: {f(fe)}", f"Cliente: {YO}  NIF {MI_NIF}",
    f"Cable 2,5mm 100m ........ {eur(bs)} €", f"Base imponible: {eur(bs)} €", f"IVA 21%: {eur(iv)} €", f"TOTAL: {eur(bs + iv)} €"],
    "gasto", num, fe, p[1], MI_NIF, bs, iv, 0, round(bs + iv, 2), foto=True)

for r in rows:
    for n in (r[4], r[5]):
        assert not n or n.startswith("IE") or nif_valido(n), (r[0], n)
with open(OUT / "respuestas.csv", "w", newline="", encoding="utf-8") as fh:
    w_ = csv.writer(fh); w_.writerow(["archivo", "tipo_esperado", "numero", "fecha", "emisor_nif", "receptor_nif", "base", "iva", "irpf", "total"])
    w_.writerows(rows)
from collections import Counter
print(f"{len(rows)} documentos en {OUT.relative_to(ROOT)}:", dict(Counter("no-factura" if r[0].startswith("nofac") else "factura" for r in rows)))
