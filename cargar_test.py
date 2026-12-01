"""Carga los ficheros de datos/test en la bandeja de prueba vía users.messages.import (NUNCA envía correo).

  python cargar_test.py --login       OAuth -> token_test.json (gmail.insert + gmail.readonly) y lo asigna al cliente de prueba
  python cargar_test.py --importar    importa los mensajes (idempotente: Message-ID determinista + rfc822msgid; etiqueta LEDGERLY_TEST si existe)

Solo lee credentials.json. Solo escribe token_test.json. No toca ningún otro token.
"""
import base64, csv, io, os, random, sqlite3, sys
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

BASE = Path(__file__).resolve().parent
try:
    from dotenv import load_dotenv; load_dotenv(BASE / ".env")
except ImportError: pass
CLIENTE_ID = int(os.environ.get("TEST_CLIENTE_ID", "2"))
BUZON = os.environ.get("TEST_MAILBOX", "").strip().lower()
PROTEGIDO_NIF = os.environ.get("PROTECTED_NIF", "").strip().upper()
PROTEGIDO_NOMBRE = os.environ.get("PROTECTED_NAME", "").strip()
TOKEN = str(BASE / "token_test.json")
SCOPES = ["https://www.googleapis.com/auth/gmail.insert", "https://www.googleapis.com/auth/gmail.readonly"]
ETIQUETA = "LEDGERLY_TEST"
TEST = BASE / "datos" / "test"


def _cliente():
    if not BUZON: sys.exit("Falta TEST_MAILBOX en .env")
    c = sqlite3.connect(BASE / "facturas.db")
    r = c.execute("SELECT id, nombre, nif FROM clientes WHERE id=?", (CLIENTE_ID,)).fetchone()
    if not r: sys.exit(f"cliente {CLIENTE_ID} no existe")
    if (PROTEGIDO_NIF and (r[2] or "").upper() == PROTEGIDO_NIF) or (PROTEGIDO_NOMBRE and PROTEGIDO_NOMBRE in (r[1] or "")):
        sys.exit("cliente de prueba incorrecto: es el cliente protegido (PROTECTED_NIF/PROTECTED_NAME)")
    return c, r


def login():
    sys.path.insert(0, str(BASE)); import config
    if not config.google_sync_enabled(): sys.exit("Gmail/Drive desactivado (GOOGLE_SYNC_ENABLED): no se pide acceso a Google.")
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    c, (cid, nombre, _) = _cliente()
    print(f"Abriendo el navegador para autorizar {BUZON} (cliente {cid} '{nombre}')...", flush=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(BASE / "credentials.json"), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, login_hint=BUZON,
                                  authorization_prompt_message="Si no se abre el navegador, visita: {url}",
                                  success_message="Autorizado. Puedes cerrar esta pestaña.")
    email = build("gmail", "v1", credentials=creds).users().getProfile(userId="me").execute()["emailAddress"]
    if email.lower() != BUZON:
        sys.exit(f"Cuenta autorizada {email} != {BUZON}. No se guarda el token.")
    Path(TOKEN).write_text(creds.to_json())
    c.execute("UPDATE clientes SET token_google=? WHERE id=?", (TOKEN, cid)); c.commit()
    print(f"OK: {TOKEN} guardado para {email}; clientes[{cid}].token_google = {TOKEN}", flush=True)


def _firma(w, h, ruido=False):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white"); d = ImageDraw.Draw(im)
    d.text((10, h // 3), "Test Autonomo | Fontaneria | 600 000 000", fill=(30, 60, 120))
    if ruido:
        px = im.load()
        for x in range(w):
            for y in range(h): px[x, y] = tuple(random.randint(0, 255) for _ in range(3))
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def _mid(clave):
    import re
    return "<" + re.sub(r"[^A-Za-z0-9._-]", "_", clave) + ".v1@ledgerly.test>"


def _mensajes():
    random.seed(42)
    filas = list(csv.DictReader(open(TEST / "respuestas.csv", encoding="utf-8")))
    asuntos = lambda f, i: ["", f"Factura {f.get('numero') or ''}".strip(), "Re: lo de la semana pasada",
                            "Documentación", "Fwd: varios", f"Factura {i}"][i % 6]
    cuerpos = ["", "Hola, te adjunto lo pendiente.\nUn saludo", "", "Adjunto factura.", "Ver adjunto."]
    jpg_inline = 0
    for i, f in enumerate(filas):
        p = TEST / f["archivo"]
        m = EmailMessage()
        m["From"] = f"Proveedor {i:02d} <facturacion{i:02d}@ejemplo.test>"; m["To"] = BUZON
        m["Subject"] = asuntos(f, i); m["Date"] = formatdate(localtime=True)
        m["Message-ID"] = _mid(f["archivo"]); m["X-Ledgerly-Test-Id"] = f["archivo"]
        m.set_content(cuerpos[i % len(cuerpos)])
        datos = p.read_bytes()
        if p.suffix.lower() == ".jpg" and jpg_inline < 2:      # 2 JPG incrustadas con Content-ID
            jpg_inline += 1; cid = make_msgid(domain="ledgerly.test")
            m.add_alternative(f'<p>{cuerpos[i % len(cuerpos)]}</p><img src="cid:{cid[1:-1]}">', subtype="html")
            m.get_payload()[1].add_related(datos, "image", "jpeg", cid=cid, filename=p.name)
        elif p.suffix.lower() == ".jpg":
            m.add_attachment(datos, maintype="image", subtype="jpeg", filename=p.name)
        else:
            m.add_attachment(datos, maintype="application", subtype="pdf", filename=p.name)
        yield f["archivo"], m
    # 3 correos solo con firma
    for k, (w, h, modo, ruido) in enumerate([(220, 70, "inline", False), (240, 80, "adjunta", False), (380, 160, "adjunta", True)]):
        m = EmailMessage(); clave = f"firma_{k + 1}"
        m["From"] = "Test Autonomo <test@ledgerly.test>"; m["To"] = BUZON; m["Subject"] = ["Re: presupuesto", "", "Gracias"][k]
        m["Date"] = formatdate(localtime=True); m["Message-ID"] = _mid(clave); m["X-Ledgerly-Test-Id"] = clave
        m.set_content("Gracias,\n--\nTest Autónomo")
        img = _firma(w, h, ruido)
        if modo == "inline":
            cid = make_msgid(domain="ledgerly.test")
            m.add_alternative(f'<p>Gracias</p><img src="cid:{cid[1:-1]}">', subtype="html")
            m.get_payload()[1].add_related(img, "image", "png", cid=cid, filename="image001.png")
        else:
            m.add_attachment(img, maintype="image", subtype="png", filename=f"image00{k + 1}.png")
        yield clave, m


def importar():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    _cliente()
    if not Path(TOKEN).exists(): sys.exit("Falta token_test.json: ejecuta primero --login")
    g = build("gmail", "v1", credentials=Credentials.from_authorized_user_file(TOKEN, SCOPES)).users()
    if g.getProfile(userId="me").execute()["emailAddress"].lower() != BUZON: sys.exit("token_test.json no es de " + BUZON)
    labels = {l["name"]: l["id"] for l in g.labels().list(userId="me").execute().get("labels", [])}
    lid = labels.get(ETIQUETA)
    if not lid: print(f"Aviso: no existe la etiqueta {ETIQUETA} (gmail.insert no puede crearla); se importa solo en INBOX")
    ya = lambda mid: bool(g.messages().list(userId="me", q=f"rfc822msgid:{mid[1:-1]}", includeSpamTrash=True).execute().get("messages"))
    hechos = []
    n = 0
    for clave, m in _mensajes():
        if ya(m["Message-ID"]): hechos.append(clave); continue
        raw = base64.urlsafe_b64encode(m.as_bytes()).decode()
        g.messages().import_(userId="me", body={"raw": raw, "labelIds": ["INBOX", "UNREAD"] + ([lid] if lid else [])},
                             internalDateSource="dateHeader", neverMarkSpam=True).execute()   # import, no send
        n += 1; print("importado", clave, flush=True)
    print(f"importados {n}, ya existentes {len(hechos)}")


if __name__ == "__main__":
    if "--login" in sys.argv: login()
    elif "--importar" in sys.argv: importar()
    else: sys.exit(__doc__)
