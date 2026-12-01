"""Generate landing/privacidad.html, terminos.html and cookies.html from the live legal source
(core/sitio.py del repo) into the B&W template tools/legal.template.html.
Also syncs the footer contact address and the Cookies link on every landing page, and the sitemap.
Usage: python3 tools/build_legal.py [path/to/site.py]   (never hand-edit the generated pages)"""
import html, importlib.util, pathlib, re, sys
if "--force" not in sys.argv:   # 2026-11-07: las páginas publicadas llevan cambios a mano (avisos de la calculadora en privacidad)
    sys.exit("build_legal: las páginas legales publicadas tienen texto que core/sitio.py aún no tiene (avisos de plazos de la "
             "calculadora, cabecera y sitemap). Pásalo primero a core/sitio.py y la plantilla; luego, con --force.")
sys.argv = [x for x in sys.argv if x != "--force"]
ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "core" / "sitio.py"   # la fuente legal del repo
spec = importlib.util.spec_from_file_location("cuadrano_site", SRC); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
LANDING = ROOT / "landing"; TPL = (ROOT / "tools" / "legal.template.html").read_text()
PAGES = {"privacy": ("privacidad", "Cómo trata Cuadrano tus datos: correo por IMAP, reenvíos, Telegram, subidas y, en beta, Gmail y Drive."),
         "terms": ("terminos", "Condiciones del servicio de Cuadrano."),
         "cookies": ("cookies", "Cuadrano solo usa cookies esenciales.")}
C = m.CONTACT
FOOT = (f'<footer><div class="wrap foot"><div>© 2026 Cuadrano</div><nav aria-label="Legal"><a href="/privacidad">Privacidad</a>'
        f'<a href="/terminos">Términos</a><a href="/cookies">Cookies</a>\n<a href="mailto:{C}">{C}</a></nav></div></footer>')

def clean(body: str) -> str:
    body = body.replace(m.APP + "/?page=", "/").replace('target="_blank"', 'target="_blank" rel="noopener"')
    return re.sub(r'class="cqs-[^"]*"', "", body)

for key, (slug, desc) in PAGES.items():
    body = clean(m.page_body("es", key, m.web_links("es", key)))
    out = TPL.replace("{{BODY}}", body).replace("{{DESC}}", html.escape(desc)).replace("{{PATH}}", "/" + slug)
    (LANDING / f"{slug}.html").write_text(out)
    print("generated", f"landing/{slug}.html", len(body), "chars")

for f in LANDING.glob("*.html"):
    s = f.read_text()
    s2 = re.sub(r"<footer>.*?</footer>", FOOT, s, flags=re.S)
    s2 = re.sub(r"mailto:[\w.+-]+@[\w.-]+", "mailto:" + C, s2)
    if s2 != s: f.write_text(s2); print("synced footer/contact", f.name)

urls = ["/", "/privacidad", "/terminos", "/cookies"]
(LANDING / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + "".join(f"  <url><loc>{m.WEB}{u}</loc></url>\n" for u in urls) + "</urlset>\n")
print("source", SRC, "· contact", C)
