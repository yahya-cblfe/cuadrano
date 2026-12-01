"""Official invoice QR codes: VeriFactu (AEAT, mandatory for companies from Jan 2027 and for the self-employed from Jul 2027)
and TicketBAI (Basque Country). The issuer's NIF, the invoice number, the date and the total come from the issuer's own
billing system, so they are used to check (and correct) what the AI read.

VeriFactu: https://www2.agenciatributaria.gob.es/wlpl/TIKE-CONT/ValidarQR?nif=B43752210&numserie=E-12345&fecha=23-04-2025&importe=123.45
TicketBAI: https://batuz.eus/QRTBAI/?id=TBAI-B12345674-230425-xxxxxxxx-xx&s=A&nf=123&i=121.00&cr=123
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _imagenes(ruta: Path, paginas: int = 2):
    """PIL images of the document: the first pages of a PDF (rendered at ~200 dpi) or the image itself."""
    from PIL import Image
    if ruta.suffix.lower() == ".pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(str(ruta))
        try:
            for i in range(min(len(pdf), paginas)):
                yield pdf[i].render(scale=200 / 72).to_pil()
        finally:
            pdf.close()
    else:
        from core.imagenes import abrir
        with abrir(ruta) as im:
            yield im.convert("RGB")


def textos_qr(ruta: str | Path) -> list[str]:
    """Text of every QR code found on the first pages / the image ([] if none or the file can't be read)."""
    try:
        import zxingcpp
    except ImportError:
        return []
    out = []
    try:
        for im in _imagenes(Path(ruta)):
            out += [r.text for r in zxingcpp.read_barcodes(im, formats=zxingcpp.BarcodeFormat.QRCode) if r.text]
    except Exception:  # noqa: BLE001  (damaged file or unsupported format: no QR)
        return out
    return out


def _fecha(dmy: str, sep: str = "-") -> str | None:
    try:
        d, m, y = (int(x) for x in dmy.split(sep))
        return date(y if y > 99 else 2000 + y, m, d).isoformat()
    except (ValueError, AttributeError):
        return None


def _importe(x: str | None) -> float | None:
    try:
        return round(float(str(x).replace(",", ".")), 2)
    except (TypeError, ValueError):
        return None


def interpretar(texto: str) -> dict | None:
    """{'fuente', 'emisor_nif', 'numero', 'fecha' (ISO), 'total'} from a VeriFactu or TicketBAI QR URL; None otherwise."""
    u = urlparse((texto or "").strip())
    q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
    host, ruta = u.netloc.lower(), u.path.lower()
    if ("agenciatributaria" in host or "aeat" in host) and "validarqr" in ruta and q.get("nif"):
        return {"fuente": "VeriFactu", "emisor_nif": q["nif"].strip().upper(), "numero": (q.get("numserie") or "").strip(),
                "fecha": _fecha(q.get("fecha", "")), "total": _importe(q.get("importe"))}
    m = re.match(r"TBAI-([A-Z0-9]{9})-(\d{2})(\d{2})(\d{2})-", (q.get("id") or "").upper())
    if m and ("tbai" in host or "batuz" in host or "tbai" in ruta):
        return {"fuente": "TicketBAI", "emisor_nif": m.group(1), "numero": f"{q.get('s', '')}{q.get('nf', '')}".strip(),
                "fecha": _fecha(f"{m.group(2)}-{m.group(3)}-{m.group(4)}"), "total": _importe(q.get("i"))}
    return None


def leer_qr(ruta: str | Path) -> dict | None:
    """The first official invoice QR (VeriFactu / TicketBAI) in the document, interpreted; None if there is none."""
    for t in textos_qr(ruta):
        r = interpretar(t)
        if r: return r
    return None
