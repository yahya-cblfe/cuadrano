"""Conversión de formatos de entrada para el motor.
- Hojas (XLSX/XLS/CSV/ODS) y documentos (DOCX/ODT) -> texto plano para la extracción con LLM.
- Imágenes TIFF/HEIC/WEBP -> PNG (una por página) para el camino de visión.
- Facturas electrónicas XML (Facturae 3.2.x, UBL Invoice/CreditNote) -> dict del motor sin LLM."""
import csv, datetime as _dt, io, os, re, tempfile, zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

PDF_EXT = (".pdf",)
IMG_NATIVA = (".jpg", ".jpeg", ".png")
IMG_CONV = (".tif", ".tiff", ".heic", ".heif", ".webp")
HOJA_EXT = (".xlsx", ".xls", ".csv", ".ods")
DOC_EXT = (".docx", ".odt")
XML_EXT = (".xml", ".xsig")
TEXTO_EXT = HOJA_EXT + DOC_EXT
IMG_EXT = IMG_NATIVA + IMG_CONV
ACEPTADOS = PDF_EXT + IMG_EXT + TEXTO_EXT + XML_EXT
MAX_PAGINAS = 10
MAX_CELDAS = 5000   # hojas enormes: solo las primeras celdas no vacías

try:
    import pillow_heif; pillow_heif.register_heif_opener()
except ImportError:
    pass

def ext(ruta) -> str:
    return Path(ruta).suffix.lower()

# ---------- texto ----------
def _valor(v, fmt: str | None = None):
    """Una celda como la ve quien abre la hoja: fechas en dd/mm/aaaa, números con ceros a la izquierda si el formato los pone
    (un NIF 02391208 guardado como número es 2391208 con formato «00000000») y sin decimales de coma flotante sobrantes."""
    if isinstance(v, _dt.datetime):
        return v.strftime("%d/%m/%Y") if (v.hour, v.minute, v.second) == (0, 0, 0) else v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, _dt.date): return v.strftime("%d/%m/%Y")
    if isinstance(v, bool) or not isinstance(v, (int, float)): return v
    if isinstance(v, float) and v.is_integer(): v = int(v)
    f = (fmt or "").strip()
    dec = re.search(r"0\.(0+)", f)   # «#,##0.00 €»: el importe se ve con 2 decimales (580,80), como en la hoja
    if isinstance(v, int):
        if re.fullmatch(r"0{2,}", f): return str(v).zfill(len(f))
        return f"{v:.{len(dec.group(1))}f}" if dec else str(v)
    return f"{v:.{len(dec.group(1))}f}" if dec else f"{v:.6f}".rstrip("0").rstrip(".")


def _filas_texto(filas) -> str:
    out, n = [], 0
    for fila in filas:
        celdas = [str(v).strip() for v in fila if v is not None and str(v).strip() != ""]
        if not celdas: continue
        out.append(" | ".join(celdas)); n += len(celdas)
        if n >= MAX_CELDAS: break
    return "\n".join(out)

# ---------- pestañas de plantilla en hojas de cálculo (solo xlsx/xls y exportaciones de Google Sheets) ----------
MARCAS_PLANTILLA = ("DD/MM/AAAA", "NOMBRE CLIENTE", "PRODUCTO 1")   # lo que deja una plantilla de factura sin rellenar


def con_marcas(texto: str) -> bool:
    t = (texto or "").upper()
    return any(m in t for m in MARCAS_PLANTILLA)


def tiene_nif(texto: str) -> bool:
    """¿Hay algún NIF/NIE/CIF con dígito de control correcto en el texto?"""
    from core.motor import nif_valido
    t = re.sub(r"(?<=\w)[.\-](?=\w)", "", (texto or "").upper())
    return any(nif_valido(m) for m in re.findall(r"(?<![A-Z0-9])(?:ES)?[A-Z]?\d{7,8}[A-Z0-9](?![A-Z0-9])", t))


def hojas_reales(textos: list[str]) -> list[str]:
    """Quita las pestañas de plantilla: con marcas (DD/MM/AAAA, Nombre Cliente, Producto 1) o, si otra pestaña sí tiene
    un NIF real, las que no tienen ninguno. Una hoja sola sin marcas se deja como está."""
    sin_marcas = [t for t in textos if not con_marcas(t)]
    hay_nif = any(tiene_nif(t) for t in sin_marcas)
    return [t for t in sin_marcas if tiene_nif(t) or not hay_nif]


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
       "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
       "p": "http://schemas.openxmlformats.org/package/2006/relationships",
       "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}


def _extra_xlsx(ruta: Path) -> list[str]:
    """Por pestaña (en orden): el texto de su encabezado/pie de página y de sus cuadros de texto. Las plantillas de factura
    de Excel suelen llevar ahí los datos del emisor (nombre, NIF, dirección), y openpyxl no los da con las celdas: sin esto,
    la factura «no es tuya» porque tu NIF no aparece en lo que se lee."""
    def rels(z, parte):
        d, n = parte.rsplit("/", 1)
        try: x = ET.fromstring(z.read(f"{d}/_rels/{n}.rels"))
        except KeyError: return {}
        return {r.get("Id"): _resolver(d, r.get("Target")) for r in x.findall("p:Relationship", _NS)}
    out = []
    try:
        with zipfile.ZipFile(ruta) as z:
            wb = ET.fromstring(z.read("xl/workbook.xml")); wr = rels(z, "xl/workbook.xml")
            for s in wb.findall("m:sheets/m:sheet", _NS):
                parte = wr.get(s.get(f"{{{_NS['r']}}}id"), ""); trozos = []
                try: hoja = ET.fromstring(z.read(parte))
                except (KeyError, ET.ParseError): out.append(""); continue
                hf = hoja.find("m:headerFooter", _NS)
                if hf is not None:
                    trozos += [_limpia_hf(x.text) for x in hf if x.text]
                for dr in hoja.findall("m:drawing", _NS):
                    destino = rels(z, parte).get(dr.get(f"{{{_NS['r']}}}id"))
                    try: d = ET.fromstring(z.read(destino)) if destino else None
                    except (KeyError, ET.ParseError): d = None
                    if d is not None:
                        for p in d.iter(f"{{{_NS['a']}}}p"):
                            t = "".join(x.text or "" for x in p.iter(f"{{{_NS['a']}}}t")).strip()
                            if t: trozos.append(t)
                out.append("\n".join(t for t in trozos if t))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError):
        return []
    return out


def _resolver(base: str, destino: str) -> str:
    if destino.startswith("/"): return destino.lstrip("/")
    partes = base.split("/")
    for p in destino.split("/"):
        if p == "..": partes.pop()
        elif p and p != ".": partes.append(p)
    return "/".join(partes)


def _limpia_hf(t: str) -> str:
    """Encabezado de Excel: «&L&"Arial,Negrita"&12EMPRESA&RNIF 12345678Z» -> «EMPRESA NIF 12345678Z» (códigos fuera)."""
    t = re.sub(r'&"[^"]*"', " ", t)                 # fuente
    t = re.sub(r"&\d+", " ", t)                     # tamaño
    t = re.sub(r"&[LCRPNDTZFAGBIUSEXYKH]", " ", t)  # sección, página, fecha, ruta, formato...
    t = t.replace("&&", "&")
    t = re.sub(r"_x000[ad]_", "\n", t)               # salto de línea escapado de OOXML
    return re.sub(r"[ \t]+", " ", t).strip()


def _xlsx_textos(ruta: Path) -> list[str]:
    import openpyxl
    comprobar_zip(ruta)   # también aquí: solo_plantillas() abre el xlsx antes que a_texto()
    wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    try: celdas = [_filas_texto([_valor(c.value, getattr(c, "number_format", None)) for c in fila] for fila in ws.iter_rows()) for ws in wb.worksheets]
    finally: wb.close()
    extra = _extra_xlsx(ruta)
    return [("\n".join(x for x in (extra[i] if i < len(extra) else "", t) if x)) for i, t in enumerate(celdas)]


def _xls_textos(ruta: Path) -> list[str]:
    import xlrd
    wb = xlrd.open_workbook(ruta)
    def v(c):
        if c.ctype == xlrd.XL_CELL_DATE:
            try: return _valor(xlrd.xldate.xldate_as_datetime(c.value, wb.datemode))
            except Exception: return c.value  # noqa: BLE001
        return _valor(c.value)
    return [_filas_texto([v(c) for c in r] for r in ws.get_rows()) for ws in wb.sheets()]


def _textos_hojas(ruta: Path) -> list[str]:
    return _xlsx_textos(ruta) if ext(ruta) == ".xlsx" else _xls_textos(ruta)


def solo_plantillas(ruta: Path) -> bool:
    """xlsx/xls cuyas pestañas con contenido son todas plantillas sin rellenar."""
    if ext(ruta) not in (".xlsx", ".xls"): return False
    t = [x for x in _textos_hojas(Path(ruta)) if x.strip()]
    return bool(t) and not hojas_reales(t)


def pdf_sin_plantillas(ruta: Path) -> int:
    """Exportación de una Google Sheet a PDF (una página o más por pestaña): se quedan solo las páginas que no son plantilla
    y el PDF se reescribe en el sitio. Devuelve cuántas páginas quedan (0 = todo eran plantillas; el fichero no se toca).
    Solo para hojas de cálculo: un PDF normal puede tener varias páginas y no pasa por aquí."""
    import pdfplumber
    import pypdfium2 as pdfium
    with pdfplumber.open(ruta) as pdf:
        textos = [(p.extract_text() or "") for p in pdf.pages]
    sin = [i for i, t in enumerate(textos) if not con_marcas(t)]
    if not sin: return 0
    if len(sin) == len(textos): return len(textos)
    src = pdfium.PdfDocument(str(ruta)); dst = pdfium.PdfDocument.new()
    try:
        dst.import_pages(src, sin)
        tmp = Path(str(ruta) + ".tmp")
        dst.save(str(tmp))
    finally:
        dst.close(); src.close()
    tmp.replace(ruta)
    return len(sin)


ZIP_EXT = (".xlsx", ".docx", ".ods", ".odt")   # Office Open XML / OpenDocument = un ZIP por dentro
MAX_ZIP_TOTAL = 100 * 1024 * 1024   # bytes descomprimidos en total
MAX_ZIP_ENTRADAS = 2000
MAX_ZIP_RATIO = 200                 # por entrada (las hojas normales comprimen 5-20x; las bombas, miles)


class ZipPeligroso(ValueError):
    """Documento que descomprimido ocuparía demasiado (zip bomb): no se abre."""


def comprobar_zip(ruta: "Path | bytes") -> None:
    """ZipPeligroso si el ZIP declara más de MAX_ZIP_TOTAL descomprimidos, demasiadas entradas o una entrada con un ratio
    de compresión absurdo. Se mira el índice del ZIP sin descomprimir nada. Acepta una ruta o los bytes (extracto del banco)."""
    try:
        with zipfile.ZipFile(io.BytesIO(ruta) if isinstance(ruta, (bytes, bytearray)) else ruta) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise ZipPeligroso("documento dañado") from e
    if len(infos) > MAX_ZIP_ENTRADAS: raise ZipPeligroso("demasiados ficheros dentro")
    if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL: raise ZipPeligroso("demasiado grande descomprimido")
    for i in infos:
        if i.file_size > 1_000_000 and i.file_size > MAX_ZIP_RATIO * max(i.compress_size, 1):
            raise ZipPeligroso("compresión sospechosa")


def a_texto(ruta: Path) -> str:
    """Texto de una hoja o documento (celdas separadas por ' | ', una fila por línea). ZipPeligroso (ValueError) si un
    xlsx/docx/ods/odt es una zip bomb."""
    e, ruta = ext(ruta), Path(ruta)
    if e in ZIP_EXT: comprobar_zip(ruta)
    if e == ".csv":
        raw = ruta.read_bytes()
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try: t = raw.decode(enc); break
            except UnicodeDecodeError: continue
        try: dialect = csv.Sniffer().sniff(t[:4096], delimiters=",;\t|")
        except csv.Error: dialect = csv.excel
        return _filas_texto(csv.reader(io.StringIO(t), dialect))
    if e in (".xlsx", ".xls"):
        return "\n\n".join(hojas_reales(_textos_hojas(ruta)))
    if e in (".ods", ".odt"):
        from odf.opendocument import load
        from odf import table, text, teletype
        doc = load(str(ruta))
        if e == ".odt":
            return "\n".join(teletype.extractText(p) for p in doc.getElementsByType(text.P) + doc.getElementsByType(text.H))
        filas = ([teletype.extractText(c) for c in r.getElementsByType(table.TableCell)]
                 for r in doc.getElementsByType(table.TableRow))
        return _filas_texto(filas)
    if e == ".docx":
        import docx
        d = docx.Document(str(ruta))
        partes = [p.text for p in d.paragraphs]
        for t in d.tables:
            partes += [" | ".join(c.text.strip() for c in r.cells) for r in t.rows]
        return "\n".join(p for p in partes if p.strip())
    raise ValueError(f"formato sin conversión a texto: {e}")

# ---------- imágenes ----------
def n_paginas(ruta: Path) -> int:
    from PIL import Image
    from core.imagenes import abrir
    with abrir(ruta) as im: return getattr(im, "n_frames", 1)

def a_imagenes(ruta: Path) -> list[Path]:
    """PNG temporales con nombre único (una por página, máx. MAX_PAGINAS) de una imagen TIFF/HEIC/WEBP. Quien las pide
    las borra (core.motor.leer)."""
    from PIL import Image, ImageSequence
    out = []
    from core.imagenes import abrir
    with abrir(ruta) as im:
        for i, p in enumerate(ImageSequence.Iterator(im)):
            if i >= MAX_PAGINAS: break
            fd, dst = tempfile.mkstemp(prefix=f"conv_{i}_", suffix=".png"); os.close(fd); dst = Path(dst)
            out.append(dst); p.convert("RGB").save(dst, "PNG")
    return out

# ---------- XML (Facturae / UBL) ----------
def _ln(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

def _hijo(el, *ruta):
    """Primer descendiente siguiendo la ruta de nombres locales (cada paso busca en cualquier profundidad)."""
    for nombre in ruta:
        if el is None: return None
        el = next((x for x in el.iter() if x is not el and _ln(x.tag) == nombre), None)
    return el

def _txt(el, *ruta) -> str:
    x = _hijo(el, *ruta) if ruta else el
    return (x.text or "").strip() if x is not None else ""

def _f(s) -> float:
    try: return float(str(s).strip().replace(",", "."))
    except (TypeError, ValueError): return 0.0

def _fecha(iso: str) -> str | None:
    p = (iso or "")[:10].split("-")
    return f"{p[2]}/{p[1]}/{p[0]}" if len(p) == 3 else None

def _nif(s: str) -> str:
    from core.motor import limpia
    return limpia(s)

def _desglose(items) -> list[dict]:
    acc = {}
    for t, b, c in items:
        k = round(t, 2); k = int(k) if k == int(k) else k
        ab = acc.setdefault(k, [0.0, 0.0]); ab[0] += b; ab[1] += c
    return [{"tipo": t, "base": round(b, 2), "cuota": round(c, 2)} for t, (b, c) in sorted(acc.items(), key=lambda x: -x[0])]

def _facturae(root) -> dict:
    def parte(p):
        nif = _txt(p, "TaxIdentification", "TaxIdentificationNumber")
        nombre = _txt(p, "CorporateName") or " ".join(x for x in (_txt(p, "Name"), _txt(p, "FirstSurname"), _txt(p, "SecondSurname")) if x)
        return _nif(nif), nombre
    en, enom = parte(_hijo(root, "SellerParty"))
    rn, rnom = parte(_hijo(root, "BuyerParty"))
    inv = _hijo(root, "Invoices", "Invoice")
    serie, numero = _txt(inv, "InvoiceSeriesCode"), _txt(inv, "InvoiceNumber")
    iva, irpf = [], 0.0
    tout = _hijo(inv, "TaxesOutputs")
    for t in (x for x in (tout.iter() if tout is not None else []) if _ln(x.tag) == "Tax"):
        if _txt(t, "TaxTypeCode") in ("01", ""):
            iva.append((_f(_txt(t, "TaxRate")), _f(_txt(t, "TaxableBase", "TotalAmount")), _f(_txt(t, "TaxAmount", "TotalAmount"))))
    tw = _hijo(inv, "TaxesWithheld")
    for t in (x for x in (tw.iter() if tw is not None else []) if _ln(x.tag) == "Tax"):
        irpf += abs(_f(_txt(t, "TaxAmount", "TotalAmount")))
    tot = _hijo(inv, "InvoiceTotals")
    base = _f(_txt(tot, "TotalGrossAmountBeforeTaxes")) if _hijo(tot, "TotalGrossAmountBeforeTaxes") is not None else sum(b for _, b, _ in iva)
    cuota = _f(_txt(tot, "TotalTaxOutputs")) if _hijo(tot, "TotalTaxOutputs") is not None else sum(c for _, _, c in iva)
    total = _f(_txt(tot, "InvoiceTotal"))
    clase = _txt(inv, "InvoiceClass").upper()
    corr = _hijo(inv, "Corrective")
    rect = clase in ("OR", "CR") or corr is not None or total < 0
    ref = (_txt(corr, "InvoiceSeriesCode") + _txt(corr, "InvoiceNumber")) if corr is not None else None
    return {"formato": "facturae", "numero": f"{serie}{numero}", "fecha": _fecha(_txt(inv, "IssueDate")),
            "emisor_nif": en, "emisor_nombre": enom, "receptor_nif": rn, "receptor_nombre": rnom,
            "base": round(base, 2), "iva": round(cuota, 2), "irpf": round(irpf, 2), "total": round(total, 2),
            "iva_desglose": _desglose(iva), "rectificativa": rect, "factura_rectificada": ref or None}

def _ubl(root) -> dict:
    nota = _ln(root.tag) == "CreditNote"
    s = -1 if nota else 1
    def parte(nombre):
        p = _hijo(root, nombre, "Party")
        nif = _txt(p, "PartyTaxScheme", "CompanyID") or _txt(p, "PartyLegalEntity", "CompanyID") or _txt(p, "PartyIdentification", "ID")
        nom = _txt(p, "PartyLegalEntity", "RegistrationName") or _txt(p, "PartyName", "Name")
        return _nif(nif), nom
    en, enom = parte("AccountingSupplierParty")
    rn, rnom = parte("AccountingCustomerParty")
    iva = []
    for tt in (x for x in root if _ln(x.tag) == "TaxTotal"):
        for st in (x for x in tt if _ln(x.tag) == "TaxSubtotal"):
            iva.append((_f(_txt(st, "TaxCategory", "Percent")), s * _f(_txt(st, "TaxableAmount")), s * _f(_txt(st, "TaxAmount"))))
    irpf = sum(abs(_f(_txt(x, "TaxAmount"))) for x in root if _ln(x.tag) == "WithholdingTaxTotal")
    lm = _hijo(root, "LegalMonetaryTotal")
    base = s * _f(_txt(lm, "TaxExclusiveAmount"))
    cuota = sum(c for _, _, c in iva)
    total = s * _f(_txt(lm, "PayableAmount") or _txt(lm, "TaxInclusiveAmount"))
    ref = _txt(root, "BillingReference", "InvoiceDocumentReference", "ID") or None
    return {"formato": "ubl", "numero": next((x.text.strip() for x in root if _ln(x.tag) == "ID" and x.text), ""),
            "fecha": _fecha(next((x.text for x in root if _ln(x.tag) == "IssueDate"), "")),
            "emisor_nif": en, "emisor_nombre": enom, "receptor_nif": rn, "receptor_nombre": rnom,
            "base": round(base, 2), "iva": round(cuota, 2), "irpf": round(-irpf if nota else irpf, 2), "total": round(total, 2),
            "iva_desglose": _desglose(iva), "rectificativa": nota or total < 0, "factura_rectificada": ref}

def leer_xml(ruta: Path) -> dict | None:
    """Dict del motor para Facturae/UBL; None si el XML no es de ninguno de los dos tipos.
    Usa ElementTree de la stdlib (no resuelve entidades externas)."""
    data = Path(ruta).read_bytes()
    if b"<!ENTITY" in data: return None   # sin entidades (billion laughs)
    root = ET.fromstring(data)
    n = _ln(root.tag)
    if n == "Facturae": return _facturae(root)
    if n in ("Invoice", "CreditNote"): return _ubl(root)
    return None
