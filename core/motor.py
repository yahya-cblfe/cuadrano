import json, os, re, tempfile
from pathlib import Path
import pdfplumber
from core import llm, formatos
from core.llm import reducir  # compat
import pandas as pd
import config


PROMPT = """Extrae de esta factura en JSON: numero, emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, fecha, base, iva, irpf, recargo, total.
numero = el número de factura. Si el documento NO es una factura (contrato, carta de pago, impuesto, presupuesto), pon numero null.
El emisor es quien EMITE y cobra la factura (empresa arriba, junto al logo). El receptor es el cliente al que va dirigida.
Números con punto decimal. La fecha SIEMPRE en formato DD/MM/AAAA. Si no hay NIF, pon null. Usa 'Base Imponible' e 'IVA' tal cual aparecen. irpf = importe de la retención de IRPF en positivo (0 si no hay). recargo = recargo de equivalencia en positivo (0 si no hay): 5,2 % de la base al 21 %, 1,4 % de la del 10 % y 0,5 % de la del 4 %; si hay varios tipos, la suma. El total es base + IVA + recargo - IRPF; ignora cuotas de dispositivos, financiación u otros cargos sin IVA."""
PROMPT_DOC = """
doc_type: qué es el documento, uno de factura, factura_simplificada (ticket), presupuesto, albaran, pedido, nomina, extracto, proforma, otro.
doc_conf: tu seguridad en doc_type, de 0 a 1."""
NIF_RE = r"\b(?:ES)?[A-Z]?-?\d{7,8}(?:-?[A-Z]|-\d)?\b"   # incl. CIF con guion antes del dígito de control
UE_IVA = "AT|BE|BG|CY|CZ|DE|DK|EE|EL|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK|XI"
VAT_UE_RE = r"\b(?:" + UE_IVA + r")\s?[0-9A-Z]{8,12}\b"   # NIF-IVA de otro país de la UE: FR32831871942, IE3668997OH, ATU12345678
NIF_FORMA_RE = r"[0-9XYZKLM]\d{7}[A-Z]|[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]|(?:" + UE_IVA + r")[0-9A-Z]{8,12}"   # forma de NIF/CIF/NIE o NIF-IVA UE
CLAVES = ["factura", "invoice", "nif", "cif", "iva", "vat", "base imponible", "total", "fecha"]

PLANTILLA = ""


def _prompt() -> str:
    """Extraction prompt; with the AI vote on (config.voto_ia_no_factura) it also asks what the document is, in the same call."""
    return PROMPT + (PROMPT_DOC if config.voto_ia_no_factura() != "off" else "")


def _schema() -> dict:
    return llm.FACTURA_DOC_SCHEMA if config.voto_ia_no_factura() != "off" else llm.FACTURA_SCHEMA


def decidir_llm(text: str, mi_nif: str, negocio: str, mi_nombre: str = "") -> dict:
    """Pregunta al LLM si el documento es ingreso o gasto para el autónomo. Devuelve {tipo, motivo}."""
    quien = f"{mi_nombre} con NIF {mi_nif}" if mi_nombre else f"el titular del NIF {mi_nif}"
    q = f"""El autónomo es {quien}; su actividad: {negocio or 'no indicada'}.
Si él EMITE la factura (aparece como emisor/proveedor, arriba o junto a 'Emisor', 'De', 'From'), es ingreso.
Si él la RECIBE (aparece como cliente/destinatario, junto a 'Cliente', 'Facturar a', 'Bill to'), es gasto.
No decidas por el tipo de servicio: otro profesional del mismo oficio puede facturarle a él, y él puede facturar cualquier cosa.
Responde JSON: {{"tipo": "ingreso" o "gasto", "motivo": "frase corta"}}
Factura:
"""
    return llm.extraer(text[:3000], q, schema=llm.DECISION_SCHEMA)


def limpia(x) -> str:
    """Normaliza un NIF: sin guiones/espacios/puntos, mayúsculas, sin prefijo ES, DNI de 7 dígitos con 0 inicial."""
    s = str(x or "").replace("-", "").replace(" ", "").replace(".", "").upper()
    if s.startswith("ES") and len(s) > 9: s = s[2:]
    if re.fullmatch(r"\d{7}[A-Z]", s) and LETRAS_DNI[int(s[:7]) % 23] == s[7]: s = "0" + s   # DNI sin el 0 inicial
    return "" if s in ("NONE", "NULL") else s

def num(x) -> float:
    """Parsea importes en formato español/inglés: '2.800,00' -> 2800.0, '1,5' -> 1.5, '1.234.567' -> 1234567.0."""
    if x is None: return 0.0
    if isinstance(x, (int, float)): return float(x)
    if isinstance(x, dict) and "cuota" in x: return num(x["cuota"])                # fila {tipo, base, cuota} del cuadro de IVA
    if isinstance(x, dict): return round(sum(num(v) for v in x.values()), 2)        # desglose por tipo devuelto como objeto
    if isinstance(x, (list, tuple)): return round(sum(num(v) for v in x), 2)
    s = str(x).replace("€", "").replace("EUR", "").replace(" ", "").replace("\u00a0", "").strip()
    if s in ("", "None", "null", "-"): return 0.0
    if re.search(r"[{\[]|%['\"]?:", s):   # "{'21%':1266.49,'10%':602.04}" (algunos modelos locales): suma de los importes
        vals = re.findall(r":['\"]?(-?\d[\d.,]*\d|-?\d)", s)
        if vals: return round(sum(num(v) for v in vals), 2)
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()+")
    if "." in s and "," in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        mil = "." if dec == "," else ","
        s = s.replace(mil, "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        v = float(s)
    except ValueError:   # texto raro del modelo: un solo importe dentro, o 0 (no cuadrará y irá a revisar)
        m = re.findall(r"\d[\d.,]*\d|\d", s)
        v = num(m[0]) if len(m) == 1 else 0.0
    return -v if neg else v

def preguntar(modelo: str, contenido: str, imagen=None) -> dict:
    """Compat: delega en llm.extraer."""
    return llm.extraer(imagen, contenido, modelo=modelo) if imagen else llm.extraer("", contenido, modelo=modelo)

DINERO_RE = r"-?\s?\d[\d.]*,\d{2,4}(?!\d|\.\d)|-?\s?\d[\d,]*\.\d{2}(?!\d)|-?\s?\d[\d.,]*\s*(?:€|EUR\b)"   # importe, no un recuento
TOTAL_ETQ = r"(?<![A-Z])(?<!SUB)(?<!SUB )TOTAL(?!\s*T\d)(?:\s+(?:A\s+PAGAR|FACTURA|FRA\.?))?"
TOTAL_FINAL_RE = re.compile(TOTAL_ETQ + r"\s*:?\s*(?:" + DINERO_RE + ")", re.I)


def _es_dinero(numero: str, resto: str = "") -> bool:
    """'64,06' / '1.234,56' / '13.00' / '13 €' sí; '13' seguido de 'llamadas' no (es un recuento)."""
    return bool(re.fullmatch(r"-?\s?\d[\d.,]*[.,]\d{2,4}", numero.strip())) or bool(re.match(r"\s*(?:€|EUR\b)", resto, re.I))

def _claves(t):
    return sum(c in t.lower() for c in CLAVES)

def texto_pagina(p) -> str:
    """extract_text de una página, con el texto girado (el pie legal vertical de Orange/Jazztel, con su CIF) leído en su
    sentido y al final: sin esto sale al revés, una palabra por línea («21890028-A / :FIC» = «CIF: A-82009812»)."""
    chars = getattr(p, "chars", [])
    girado = [c for c in chars if not c.get("upright", True)]
    if not girado or len(girado) > 0.3 * len(chars):   # página entera girada: como siempre
        return p.extract_text() or ""
    t = p.filter(lambda o: o.get("object_type") != "char" or o.get("upright", True)).extract_text() or ""
    lineas = []
    for sentido, sel in (("btt", lambda c: c["matrix"][1] > 0), ("ttb", lambda c: c["matrix"][1] < 0)):
        sub = p.filter(lambda o, sel=sel: o.get("object_type") == "char" and not o.get("upright", True) and sel(o))
        cols = {}
        for w in sub.extract_words(char_dir_rotated=sentido): cols.setdefault(round(w["x0"] / 3), []).append(w)
        for k in sorted(cols, reverse=sentido == "ttb"):
            ws = sorted(cols[k], key=lambda w: -w["bottom"] if sentido == "btt" else w["top"])
            lineas.append(" ".join(w["text"] for w in ws))
    return "\n".join([t] + lineas)

def pagina_factura(pdf) -> str:
    """Texto de la factura: la primera página que parece factura y las siguientes hasta el TOTAL final
    (las facturas largas siguen en la página 2; se ignoran páginas posteriores, p.ej. plantillas)."""
    textos = [texto_pagina(p) for p in pdf.pages]
    ini = next((i for i, t in enumerate(textos) if _claves(t) >= 6 and re.search(NIF_RE, t.upper())), None)
    if ini is None:   # factura larga: la 1ª página tiene NIFs pero los totales están en otra
        ini = next((i for i, t in enumerate(textos) if _claves(t) >= 3 and re.search(NIF_RE, t.upper())), None)
    if ini is None:
        return max(textos, key=_claves, default="")
    partes = []
    for t in textos[ini:]:
        partes.append(t)
        if TOTAL_FINAL_RE.search(t): break
    return "\n".join(partes)

NUM_RE = r"(\d[\d.,]*\d|\d)"
SEP = r"[\s:|;=]*"   # separadores, incl. " | " de celdas de hojas (formatos._filas_texto)
SNUM_RE = r"(-?\s?\d[\d.,]*\d|-?\s?\d)"   # con signo (rectificativas)
TIPOS_IVA = (21, 10, 4, 0)
RECARGO_EQ = {21: 5.2, 10: 1.4, 4: 0.5}   # recargo de equivalencia sobre la base de ese tipo de IVA
IMPORTE_RE = r"-?\d[\d.]*,\d{2,4}(?!\d|\.\d)|-?\d[\d,]*\.\d{2}(?!\d)"   # 1.234,56 / 1,234.56: un importe, no un recuento


def _cuota_de(tipo: float, base: float, cuota: float) -> bool:
    """La cuota es la de ese tipo sobre esa base (con el redondeo de sumar línea a línea)."""
    return abs(abs(base) * tipo / 100 - abs(cuota)) <= max(0.05, abs(base) * 0.005)


def _fila_base_cuota(L: str, desglose: list) -> bool:
    """'Total 123,96 € 26,03 €' al pie del cuadro de IVA: suma de bases y de cuotas, no el total de la factura.
    Sin desglose leído, solo si la línea no dice nada más (un ticket 'TOTAL 10,00 CAMBIO 2,10' sí es el total)."""
    v = [num(x) for x in re.findall(IMPORTE_RE, L)]
    if len(v) != 2 or not v[0]: return False
    if desglose and abs(sum(b for _, b, _ in desglose) - v[0]) <= 0.02 and abs(sum(c for _, _, c in desglose) - v[1]) <= 0.02:
        return True
    solo = not re.sub(r"TOTAL(?:ES)?|€|EUR|[\s:|;]", "", re.sub(IMPORTE_RE, "", L), flags=re.I)
    return solo and any(_cuota_de(t, v[0], v[1]) for t in TIPOS_IVA if t)

def totales_impresos(text: str) -> dict:
    """Lee del texto SUBTOTAL/BASE IMPONIBLE, IVA (con desglose por tipo), IRPF y TOTAL impresos.
    Devuelve dict con las claves encontradas: base, iva, irpf, total, desglose [(tipo, base, cuota)]."""
    if not text: return {}
    r, desglose, iva_simple, base_ult, cuotas, bases_tipo = {}, [], None, None, [], {}
    for linea in text.splitlines():
        L = linea.strip()
        for m in re.finditer(r"\b(?:SUBTOTAL|BASE\s+IMPONIBLE|TAX\s+BASE|TAXABLE\s+AMOUNT)(?!\s*T\d)"
                             r"(?:\s*[(\[]?\s*(\d{1,2}(?:[.,]\d+)?)\s*%\s*[)\]]?)?" + SEP + SNUM_RE + r"(?![\d.,]|\s*%)", L, re.I):
            base_ult = num(m.group(2))   # 'Base imponible 21 % 341,33': el 21 es el tipo, no la base
            if m.group(1): t_ = round(num(m.group(1))); bases_tipo[t_] = round(bases_tipo.get(t_, 0) + base_ult, 2)
        for m in re.finditer(TOTAL_ETQ + SEP + SNUM_RE, L, re.I):
            if _es_dinero(m.group(1), L[m.end():]) and not _fila_base_cuota(L, desglose): r["total"] = num(m.group(1))
        if re.search(r"TOTAL", L, re.I):   # 'Sub Total a pagar 56,57', 'Total a pagar 64,06'...: candidatos para cuadrar con base + IVA
            r.setdefault("totales", []).extend(num(x) for x in re.findall(IMPORTE_RE, L))
        for m in re.finditer(r"(\d{1,2}(?:[.,]\d+)?)\s*%\s*:?\s+" + SNUM_RE + r"\s*€?\s+" + SNUM_RE, L):
            if re.search(r"IRPF|RETENC", L, re.I): continue
            tipo, base, cuota = num(m.group(1)), num(m.group(2)), num(m.group(3))
            if _cuota_de(tipo, base, cuota): desglose.append((round(tipo), base, cuota))   # '1 74,34 € 21% 89,95 € 89,95 €' es una línea de concepto (precios con IVA)
        if re.search(r"\b(?:IVA|VAT)\b", L, re.I) and not desglose:
            m = re.search(r"\b(?:IVA|VAT)\b\s*(?:[(\[]?\s*(\d{1,2}(?:[.,]\d+)?)\s*%\s*[)\]]?)?" + SEP + SNUM_RE + r"(?![\d.,]|\s*%)", L, re.I)
            if m:
                iva_simple = (round(num(m.group(1))) if m.group(1) else None, num(m.group(2)))
                if m.group(1) and iva_simple not in cuotas: cuotas.append(iva_simple)   # 'IVA 21%: 118,22' (cuota de un tipo)
        m = re.search(r"\bIRPF\b[^\d|;=:-]*(?:\(?\s*\d{1,2}(?:[.,]\d+)?\s*%\s*\)?)?" + SEP + r"-?\s*" + SNUM_RE + r"(?![\d.,]|\s*%)", L, re.I)
        if m: r["irpf"] = abs(num(m.group(1)))
        elif re.search(r"\bIRPF\b\s*:?\s*-\s*$", L, re.I): r["irpf"] = 0.0
        mrec = re.search(r"recargo\s+(?:de\s+)?equiv(?:alencia)?\.?"
                         r"(?:\s*[(\[]?\s*\d{1,2}(?:[.,]\d+)?\s*%\s*[)\]]?)?" + SEP + SNUM_RE + r"(?![\d.,]|\s*%)", L, re.I)
        if mrec and not re.search(r"consorcio|fraccionamiento", L, re.I):
            r["recargo"] = round(r.get("recargo", 0) + num(mrec.group(1)), 2)   # una línea por tipo; se suman
    if base_ult is not None: r["base"] = base_ult
    if len(bases_tipo) >= 2:   # 'Base imponible 4 % …' / 'IVA 4 % …' / 'Base imponible 21 % …': la base es la suma
        r["base"] = round(sum(bases_tipo.values()), 2)
        por = {}
        for t_, c_ in cuotas: por[t_] = round(por.get(t_, 0) + c_, 2)
        des = [(t_, b_, por[t_]) for t_, b_ in sorted(bases_tipo.items(), key=lambda x: -x[0]) if t_ in por]
        if not desglose and len(des) == len(bases_tipo) and all(_cuota_de(t_, b_, c_) for t_, b_, c_ in des): desglose = des
    if desglose:
        r["desglose"] = desglose; r["iva"] = round(sum(x[2] for x in desglose), 2)
    elif len({t for t, _ in cuotas}) >= 2:   # 'IVA 21%: 118,22' + 'IVA 10%: 354,23': varios tipos, cada uno con su cuota
        suma = round(sum(c for _, c in cuotas), 2)
        if iva_simple[0] is None and abs(iva_simple[1] - suma) > 0.02: return r   # 'Total IVA' impreso que no es la suma: no se usa
        tots = [t for t in r.get("totales", []) + [r.get("total")] if t is not None]
        rec = float(r.get("recargo") or 0)
        extras = (0.0, rec) if rec else (0.0,)
        if "base" in r and tots and not any(abs(r["base"] + suma + extra - r.get("irpf", 0) - t) <= 0.02
                                            for t in tots for extra in extras):
            return r   # las cuotas no cuadran con la base y el total impresos (p. ej. 'IVA 10%' en una línea de concepto)
        r["iva"] = suma
        des = bases_por_tipo(text, cuotas, r["base"]) if "base" in r else None
        if des: r["desglose"] = des
    elif iva_simple:
        r["iva"] = iva_simple[1]
        if iva_simple[0] is not None and "base" in r: r["desglose"] = [(iva_simple[0], r["base"], iva_simple[1])]
    return r

def bases_por_tipo(text: str, cuotas: list, base: float) -> list | None:
    """[(rate, base, cuota)] for an invoice that prints only each rate's cuota: bases from the item lines that end with
    'rate% amount' (exact), otherwise cuota / rate with the rounding remainder on the largest base. None if neither adds up."""
    por = {}
    for t, c in cuotas: por[t] = round(por.get(t, 0) + c, 2)
    lineas = {}
    for L in text.splitlines():
        if re.search(r"\b(?:IVA|VAT|TOTAL|SUBTOTAL|BASE|TAX)\b", L, re.I): continue   # líneas de totales, no de conceptos
        m = re.search(r"(\d{1,2})\s*%\s+" + SNUM_RE + r"\s*(?:€|EUR)?\s*$", L.strip())
        if m and int(m.group(1)) in por: lineas[int(m.group(1))] = round(lineas.get(int(m.group(1)), 0) + num(m.group(2)), 2)
    exacta = [(t, lineas.get(t, 0.0), c) for t, c in por.items()]
    if desglose_valido(exacta, base, sum(por.values())): return exacta
    resto = 0 if 0 in por else max((t for t in por if t), key=lambda t: por[t] * 100 / t)
    calc = {t: round(c * 100 / t, 2) for t, c in por.items() if t != resto}
    calc[resto] = round(base - sum(calc.values()), 2)
    calc_ = [(t, calc[t], c) for t, c in por.items()]
    return calc_ if calc[resto] >= 0 and desglose_valido(calc_, base, sum(por.values())) else None


def desglose_valido(desglose: list | None, base: float, iva: float, tol: float = 0.02) -> list[dict] | None:
    """Lista JSON-able [{tipo, base, cuota}] si cuadra con base/iva y tipos válidos; si no None."""
    if not desglose: return None
    if any(t not in TIPOS_IVA for t, _, _ in desglose): return None
    if abs(sum(b for _, b, _ in desglose) - base) > tol or abs(sum(c for _, _, c in desglose) - iva) > tol: return None
    for t, b, c in desglose:
        if abs(b * t / 100 - c) > max(tol, 0.006 * len(desglose) + 0.01): return None
    return [{"tipo": t, "base": round(b, 2), "cuota": round(c, 2)} for t, b, c in sorted(desglose, key=lambda x: -x[0])]

def _centimos(x: float) -> float:
    """Céntimos como se imprimen (el redondeo de round() es bancario y no coincide con la factura)."""
    signo = -1 if x < 0 else 1
    return signo * float(f"{abs(x) + 1e-9:.2f}")

def recargo_de_desglose(des) -> float:
    """Suma del recargo de equivalencia legal sobre cada base del desglose. 0 si no hay líneas de 21/10/4."""
    if not des: return 0.0
    s, n = 0.0, 0
    for fila in des:
        if isinstance(fila, dict): t, b = fila.get("tipo"), fila.get("base")
        elif isinstance(fila, (list, tuple)) and len(fila) >= 2: t, b = fila[0], fila[1]
        else: continue
        t = round(num(t))
        if t not in RECARGO_EQ: continue
        b = num(b)
        if not b: continue
        s += _centimos(abs(b) * RECARGO_EQ[t] / 100) * (1 if b > 0 else -1); n += 1
    return round(s, 2) if n else 0.0

def recargo_de_tipo_unico(base: float, iva: float) -> float:
    """Recargo legal si el IVA es de un solo tipo (21/10/4), con el signo de la base. 0 si no."""
    base, iva = float(base or 0), float(iva or 0)
    if not base: return 0.0
    pct = abs(iva) / abs(base) * 100
    for t, tasa in RECARGO_EQ.items():
        if abs(pct - t) <= 0.5 and _cuota_de(t, base, iva):
            return _centimos(abs(base) * tasa / 100) * (1 if base > 0 else -1)
    return 0.0

def _ecuacion(base, iva, total, irpf=0.0, extra=0.0, tol: float = 0.02) -> bool:
    """base + IVA + extra − IRPF = total. extra es el recargo de equivalencia (0 si no hay)."""
    base, iva, total, irpf, extra = (float(x or 0) for x in (base, iva, total, irpf, extra))
    if total == 0: return False
    return (abs(base + iva + extra - total) <= tol or abs(base + iva + extra - irpf - total) <= tol
            or abs(base + iva + extra - abs(irpf) - total) <= tol)

def aplicar_impresos(d: dict, text: str, tol: float = 0.02) -> dict:
    """Prefiere los importes impresos a los del modelo; calcula iva_desglose (o None si no cuadra)."""
    imp = totales_impresos(text)
    cambios = []
    irpf_ = abs(float(imp.get("irpf", d.get("irpf") or 0) or 0)) * (-1 if float(imp.get("base", d.get("base") or 0) or 0) < 0 else 1)   # mismo signo que la base (signo_irpf)
    extra = float(imp["recargo"]) if imp.get("recargo") else (recargo_de_desglose(imp.get("desglose")) or None)
    if "base" in imp and "iva" in imp and imp.get("totales") and not ("total" in imp and cuadra_ok(imp["base"], imp["iva"], imp["total"], irpf_, recargo=extra)):
        cand = [t for t in imp["totales"] if cuadra_ok(imp["base"], imp["iva"], t, irpf_, recargo=extra)]
        if cand: imp["total"] = cand[-1]            # p. ej. 'Sub Total a pagar 56,57' (el 'Total a pagar' suma cuotas de móviles)
        else: imp.pop("total", None)              # ningún total impreso cuadra con base + IVA (+ recargo): no se usa
    if "iva" not in imp and "base" in imp and "total" in imp and imp["base"]:
        rec = float(imp.get("recargo") or 0)
        ir_mod = float(d.get("irpf") or 0)
        calc = round(imp["total"] - imp["base"] + ir_mod - rec, 2)
        if any(abs(calc / imp["base"] * 100 - t) <= 0.6 for t in TIPOS_IVA): imp["iva"] = calc   # un tipo de IVA real
        elif not rec:
            signo = 1 if imp["base"] > 0 else -1
            for tipo, tasa in RECARGO_EQ.items():
                rec_t = _centimos(abs(imp["base"]) * tasa / 100) * signo
                calc2 = round(imp["total"] - imp["base"] + ir_mod - rec_t, 2)
                if abs(calc2 / imp["base"] * 100 - tipo) <= 0.6:   # el hueco es IVA + recargo de equivalencia, no un tipo raro
                    imp["iva"], imp["recargo"] = calc2, rec_t; break
            else:
                imp.pop("total", None)
        else: imp.pop("total", None)              # p. ej. 'Total 13 llamadas' frente a base 46,75: no es el total
    for k in ("base", "iva", "irpf", "total"):
        if k in imp and abs(float(d.get(k) or 0) - imp[k]) > tol:
            cambios.append(k); d[k] = imp[k]
    if imp.get("recargo") and abs(float(d.get("recargo") or 0) - float(imp["recargo"])) > tol:
        cambios.append("recargo"); d["recargo"] = float(imp["recargo"])
    elif imp.get("recargo"): d["recargo"] = float(imp["recargo"])
    # IRPF leido como porcentaje (p.ej. 15) en vez de importe: corrige si base*%/100 cuadra con el total
    b, i, ir, t = (float(d.get(k) or 0) for k in ("base", "iva", "irpf", "total"))
    rec = float(d.get("recargo") or 0)
    signo = 1 if b > 0 else -1
    if ir in (1, 2, 7, 15, 19) and b and abs(b + i + rec - ir - t) > tol \
            and abs(b + i + rec - round(abs(b) * ir / 100, 2) * signo - t) <= tol:
        d["irpf"] = round(abs(b) * ir / 100, 2) * signo; cambios.append("irpf")
    des = imp.get("desglose")
    if not des and not text and desglose_valido(d.get("cuadro_leido"), float(d.get("base") or 0), float(d.get("iva") or 0)):
        des = d["cuadro_leido"]   # foto: cuadro de IVA de la segunda lectura, si cuadra
    if not des and float(d.get("base") or 0) != 0:         # tipo único deducido del modelo/impresos
        t = round(float(d.get("iva") or 0) / float(d["base"]) * 100)
        if t in TIPOS_IVA: des = [(t, float(d["base"]), float(d.get("iva") or 0))]
    d["iva_desglose"] = desglose_valido(des, float(d.get("base") or 0), float(d.get("iva") or 0))
    if not d.get("recargo"):
        b_, i_, t_ = (float(d.get(k) or 0) for k in ("base", "iva", "total"))
        for candidato in (recargo_de_desglose(des), recargo_de_tipo_unico(b_, i_)):
            if candidato and not _ecuacion(b_, i_, t_, d.get("irpf"), 0) and _ecuacion(b_, i_, t_, d.get("irpf"), candidato):
                d["recargo"] = candidato; break
    signo_irpf(d)   # rectificativa: la retención también se abona
    if cambios: d["motivo_importes"] = "importes impresos (" + ", ".join(cambios) + ")"
    return d

RECT_TITULO = re.compile(r"factura\s+rectificativa|\babono\b|credit\s+note|nota\s+de\s+cr[eé]dito", re.I)
RECT_REF = re.compile(r"(?:rectifica\s+(?:a\s+)?(?:la\s+)?factura|factura\s+rectificada|factura\s+original|"
                      r"corrects?\s+invoice|original\s+invoice)\s*(?:n[ºo°.]*\s*)?:?\s*([A-Z0-9][A-Z0-9/._-]*[A-Z0-9]|[A-Z0-9])", re.I)

def rectificativa(text: str, total: float = 0.0) -> tuple[bool, str | None]:
    """(es_rectificativa: bool, factura_rectificada: str|None). Por título/texto o total negativo."""
    t = text or ""
    m = RECT_REF.search(t)
    ref = m.group(1).rstrip(".") if m else None
    titulo = " ".join([l for l in t.splitlines() if l.strip()][:2])   # solo el título: "abono en cuenta" no cuenta
    es = bool(RECT_TITULO.search(titulo)) or bool(m) or float(total or 0) < 0
    return es, ref

def signo_irpf(d: dict) -> dict:
    """IRPF con el mismo signo que la base (negativo en rectificativas)."""
    v = abs(float(d.get("irpf") or 0))
    d["irpf"] = -v if float(d.get("base") or 0) < 0 and float(d.get("total") or 0) < 0 else v
    return d

MAX_TEXTO_LLM = 8000   # caracteres que se mandan a la IA: cabecera (datos) + final (totales); el resto solo cuesta dinero
MAX_PAGINAS_IMAGEN = 3  # TIFF multipágina / PDF escaneado: como mucho 3 páginas leídas por la IA


def _recorte(text: str) -> str:
    """Texto para la IA: entero si es corto; si no, los primeros 6000 caracteres y los últimos 2000 (totales)."""
    return text if len(text) <= MAX_TEXTO_LLM else text[:6000] + "\n[…]\n" + text[-2000:]


def _pdf_a_imagenes(ruta: Path, n: int = MAX_PAGINAS_IMAGEN) -> list[Path]:
    """Páginas de un PDF escaneado (sin texto) como PNG (lado ~1600 px) para la lectura con IA de imágenes."""
    import pypdfium2 as pdfium
    out, pdf = [], pdfium.PdfDocument(str(ruta))
    try:
        for i in range(min(n, len(pdf))):
            pg = pdf[i]; w, h = pg.get_size()
            img = pg.render(scale=max(1.0, 1600 / max(w, h, 1))).to_pil()
            fd, p = tempfile.mkstemp(prefix=f"scan_{i}_", suffix=".png"); os.close(fd); p = Path(p)   # único: nunca el de otro cliente
            out.append(p); img.save(p)
    finally:
        pdf.close()
    return out


def _por_paginas(paginas: list, prompt: str, extra: str = "") -> dict:
    """Lee página a página (máx. MAX_PAGINAS_IMAGEN), para en la primera con número de factura y la vuelve a leer con
    otra instrucción (segunda lectura independiente, ver _verificar)."""
    d, leida = {}, None
    for p in paginas[:MAX_PAGINAS_IMAGEN]:
        d, leida = llm.extraer(p, prompt, schema=_schema()), p
        if str(d.get("numero") or "").strip().lower() not in ("", "none", "null"): break
    return _verificar(d, leida, extra) if leida is not None else d


PROMPT_VERIFICA = """Eres auditor. Copia de este documento, EXACTAMENTE como aparecen impresos, estos datos en JSON:
numero, emisor_nombre, emisor_nif, receptor_nombre, receptor_nif, fecha, base, iva, irpf, recargo, total.
No calcules ni corrijas nada: copia cada importe del sitio donde está impreso (base imponible, cuota de IVA, recargo de equivalencia, retención, total).
recargo = importe del recargo de equivalencia (5,2 % / 1,4 % / 0,5 %; suma si hay varios tipos). 0 si no está impreso. No lo metas en el IVA.
desglose: lista con una entrada {tipo, base, cuota} por cada línea del cuadro de IVA impreso (tipo en %, p. ej. 21);
lista vacía si no hay cuadro de IVA.
Números con punto decimal. Fecha DD/MM/AAAA. Si un dato no aparece, null."""


def _sin_signos(x) -> str:
    return re.sub(r"[\s\-/._]", "", str(x or "")).upper()


def numero_impreso(numero, text: str) -> str:
    """Número de factura tal como está impreso. Si el modelo le pegó palabras de otra línea («TERUEL-ESPAÑA B / 41»: el final
    de la dirección del cliente sobre la columna del número) y solo la cola está impresa en una línea, se queda la cola.
    Solo se quita una cabeza sin cifras: nunca parte de una serie como «FV 2026»."""
    n = str(numero or "").strip()
    if not text or not n: return n
    lineas = [_sin_signos(l) for l in text.splitlines()]
    if any(_sin_signos(n) in l for l in lineas): return n
    pal = n.split()
    for k in range(1, len(pal)):
        cabeza, cola = " ".join(pal[:k]), " ".join(pal[k:])
        if re.search(r"\d", cabeza) or not re.search(r"\d", cola) or len(re.sub(r"\W", "", cabeza)) < 4: continue
        if any(_sin_signos(cola) in l for l in lineas) and _sin_signos(cabeza) in _sin_signos(text): return cola
    return n


_OCR_SERIE = str.maketrans({"P": "F", "0": "O"})   # la lectura canónica: F leída como P, O leída como 0


def _serie_contador(numero: str) -> tuple[str, str] | None:
    """(prefijo de la serie, contador). El contador es el último grupo de cifras (el que va tras el último
    separador, o las cifras finales si el número no separa la serie). None si no hay serie, o si en ella no
    cabe un F/P ni un O/0. 'F0-103' -> ('F0', '103'); 'P2026004' -> ('P', '2026004')."""
    n = str(numero or "")
    i = len(n)
    while i > 0 and not (n[i - 1].isascii() and n[i - 1].isalnum()): i -= 1
    fin = i
    while i > 0 and n[i - 1].isascii() and n[i - 1].isdigit(): i -= 1
    if i == fin: return None
    serie = "".join(ch for ch in n[:i] if ch.isascii() and ch.isalnum()).upper()
    if not serie or not (re.search(r"[A-Z]", serie) or "0" in serie): return None
    return serie, n[i:fin]


def corregir_numero_ocr(numero: str, previos: list[str]) -> str:
    """Corrige el prefijo de la serie (no el contador) cuando solo cambia por F↔P u O↔0
    y ese emisor ya tiene la otra grafía en al menos dos facturas, con el contador del mismo ancho.
    No llama a la IA. Si las dos grafías ya conviven, no toca nada."""
    n = str(numero or "").strip()
    partes = _serie_contador(n)
    if not partes or not previos: return n
    serie, contador = partes
    cuentas: dict[str, dict[str, int]] = {}
    anchos: dict[str, list[int]] = {}
    for p in previos:
        sp = _serie_contador(str(p or ""))
        if not sp: continue
        cuentas.setdefault(sp[0].translate(_OCR_SERIE), {}).setdefault(sp[0], 0)
        cuentas[sp[0].translate(_OCR_SERIE)][sp[0]] += 1
        anchos.setdefault(sp[0], []).append(len(sp[1]))
    opciones = cuentas.get(serie.translate(_OCR_SERIE)) or {}
    establecidos = [k for k, v in opciones.items() if v >= 2]
    if serie in establecidos or len(establecidos) != 1: return n
    bueno = establecidos[0]
    if bueno == serie or (anchos.get(bueno) or []).count(len(contador)) < 2: return n
    out, i = [], 0
    for ch in n:
        if i < len(serie) and ch.isascii() and ch.isalnum():
            out.append(bueno[i] if serie[i] != bueno[i] else ch)
            i += 1
        else:
            out.append(ch)
    return "".join(out) if i == len(serie) else n


def diferencias(a: dict, b: dict) -> list[str]:
    """Fields where two readings of the same document disagree (amounts ±0,02 €, number without spaces/dashes,
    same date, same pair of NIFs whatever the roles)."""
    out = [k for k in ("base", "iva", "total") if abs(num(a.get(k)) - num(b.get(k))) > 0.02]
    if _sin_signos(a.get("numero")) != _sin_signos(b.get("numero")): out.append("numero")
    fa, fb = _fecha(a.get("fecha")), _fecha(b.get("fecha"))
    if (fa is None) != (fb is None) or (fa is not None and fa.date() != fb.date()): out.append("fecha")
    for k, et in (("emisor_nif", "emisor"), ("receptor_nif", "receptor")):   # roles too: a swapped issuer/client is an error
        x, y = (limpia(d_.get(k)) for d_ in (a, b))
        x, y = ("" if v in ("NONE", "NULL", "SINNIF") else v for v in (x, y))
        if x != y: out.append(et)
    return out


def cuadro_filas(cuadro) -> list:
    """[(rate, base, cuota)] from the VAT breakdown returned by the model (list or dict, amounts as text or numbers)."""
    if isinstance(cuadro, dict): cuadro = [cuadro] if "tipo" in cuadro else list(cuadro.values())
    if not isinstance(cuadro, list): return []
    try:
        filas = [(num(x.get("tipo")), num(x.get("base")), num(x.get("cuota"))) for x in cuadro if isinstance(x, dict)]
    except (TypeError, ValueError):
        return []
    filas = [f for f in filas if f[1] or f[2]]
    if any(round(t) not in TIPOS_IVA or abs(t - round(t)) > 0.01 for t, _, _ in filas): return []
    return [(round(t), b, c) for t, b, c in filas]


def cuadro_no_suma(d: dict, cuadro) -> bool:
    """True when the printed VAT breakdown copied in the second reading is consistent in itself (real rates, each
    cuota = base x rate) but its bases or cuotas do not add up to the base / IVA that was read: one of the two figures
    was misread, even if both readings agree (e.g. 'Base imponible 2.468,85' read as 2.668,85 twice)."""
    filas = cuadro_filas(cuadro)
    if not filas: return False
    if any(abs(abs(b) * t / 100 - abs(c)) > 0.02 for t, b, c in filas): return False   # cuadro mal copiado: no prueba nada
    sb, sc = abs(sum(b for _, b, _ in filas)), abs(sum(c for _, _, c in filas))
    return abs(sb - abs(num(d.get("base")))) > 0.02 or abs(sc - abs(num(d.get("iva")))) > 0.02


def _verificar(d: dict, pagina, extra: str = "") -> dict:
    """Second, independent reading of a photo/scan (other instruction): marks d['doble_lectura'] = 'ok' or
    'difiere: total, fecha…'. A photo is only approved on its own when both readings agree."""
    from core.ia_limites import LimiteIA
    try:
        d2 = llm.extraer(pagina, PROMPT_VERIFICA + extra, schema=llm.VERIFICA_SCHEMA)
    except (LimiteIA, llm.IASaturada):   # IA saturada: el documento entero se lee más tarde, no se manda a revisar
        raise
    except Exception:  # noqa: BLE001  (sin segunda lectura no se aprueba sola)
        d["doble_lectura"] = "no se pudo"; return d
    if not d2.get("desglose") and isinstance(d2.get("iva"), (list, dict)): d2["desglose"] = d2["iva"]   # qwen2.5vl: el cuadro en 'iva'
    dif = diferencias(d, d2)
    if cuadro_no_suma(d, d2.get("desglose")): dif.append("desglose de IVA")
    else: d["cuadro_leido"] = cuadro_filas(d2.get("desglose"))
    d["doble_lectura"] = ("difiere: " + ", ".join(dif)) if dif else "ok"
    return d


PROMPT_SEGUNDA = ("Segunda lectura, independiente, de una factura. Tienes la imagen de la página (si la hay) y su texto. "
                  "Mira la maquetación: quién EMITE (cabecera, logotipo, «Emisor», «De», datos arriba) y quién RECIBE («Cliente», "
                  "«Facturar a», «Destinatario»). Copia los datos tal como están impresos; si un nombre no aparece, déjalo vacío.")

def segunda_lectura(ruta: Path, text: str, mi_nif: str) -> dict | None:
    """Otra lectura de un documento con texto (PDF u hoja) con la imagen de su primera página y el texto juntos. None si
    no se pudo (IA saturada, sin presupuesto o error): entonces se queda con la primera lectura, por revisar."""
    from core.ia_limites import LimiteIA
    prompt = PROMPT_SEGUNDA + f"\nMi NIF es {mi_nif}.\nTexto del documento:\n" + _recorte(text or "")
    paginas = []
    try:
        if formatos.ext(ruta) == ".pdf": paginas = _pdf_a_imagenes(ruta)[:1]
        return llm.extraer(paginas[0] if paginas else "", prompt, schema=FACTURA_SCHEMA_2)
    except (LimiteIA, llm.IASaturada):
        return None
    except Exception:  # noqa: BLE001
        return None
    finally:
        for p in paginas: Path(p).unlink(missing_ok=True)

FACTURA_SCHEMA_2 = llm.FACTURA_SCHEMA

def contrastar(d: dict, d2: dict, tipo: str, mi_nif: str) -> list[str]:
    """Campos en que la segunda lectura no coincide con la primera: importes, número, fecha y si es ingreso o gasto
    (por dónde está tu NIF en la segunda lectura). Vacío = coinciden."""
    dif = [k for k in diferencias(d, d2) if k not in ("emisor", "receptor")]   # los papeles se comparan por el tipo
    yo = limpia(mi_nif)
    t2 = "ingreso" if limpia(d2.get("emisor_nif")) == yo else "gasto" if limpia(d2.get("receptor_nif")) == yo else None
    if t2 and t2 != tipo: dif.append("ingreso/gasto")
    return dif

def leer(ruta: Path, mi_nif: str) -> tuple[dict, str]:
    """Extrae los campos de la factura con el LLM. Devuelve (datos, texto_pdf); texto vacío para imágenes."""
    extra = (f"\nMi NIF es {mi_nif}. Si el emisor no soy yo y el documento indica un cliente o receptor, ese receptor soy yo. "
             "Si no indica ningún receptor (ticket o factura simplificada), deja receptor_nif vacío: no lo inventes.")
    e = formatos.ext(ruta)
    if e in formatos.XML_EXT:
        d = formatos.leer_xml(ruta)
        return (d, "") if d else ({"error": "XML no es Facturae ni UBL"}, "")
    if e in formatos.TEXTO_EXT:
        try: text = formatos.a_texto(ruta)
        except formatos.ZipPeligroso: return {"error": "descartada"}, ""   # zip bomb o documento dañado: ni se abre
        if not text.strip(): return {"error": "documento vacío"}, ""
        nifs = re.findall(NIF_RE, text.upper())
        return llm.extraer(_recorte(text), _prompt() + extra + f"\nNIFs encontrados: {nifs[:10]}.\nFactura:\n", schema=_schema()), text
    if e in formatos.IMG_CONV:
        paginas = formatos.a_imagenes(ruta)
        try:
            return _por_paginas(paginas, _prompt() + extra, extra), ""   # TIFF multipágina: primera página con número
        finally:
            for p in paginas: p.unlink(missing_ok=True)
    if e != ".pdf":   # foto (jpg, png...): también con segunda lectura
        return _por_paginas([Path(ruta)], _prompt() + extra, extra), ""
    with pdfplumber.open(ruta) as pdf:
        text = pagina_factura(pdf)
    if not text.strip():   # PDF escaneado (foto de una factura dentro de un PDF): la IA lo lee como imagen
        paginas = _pdf_a_imagenes(ruta)
        try:
            return (_por_paginas(paginas, _prompt() + extra, extra) if paginas else {"error": "PDF vacío"}), ""
        finally:
            for p in paginas: p.unlink(missing_ok=True)
    nifs = re.findall(NIF_RE, text.upper())
    return llm.extraer(_recorte(text), _prompt() + extra + f"\nNIFs encontrados: {nifs[:10]}.\nFactura:\n", schema=_schema()), text


PROVEEDORES = {"JAZZTEL": "A82009812", "ORANGE": "A82009812", "MOVISTAR": "A82018474",
               "VODAFONE": "A80907397", "IBERDROLA": "A95758389", "ENDESA": "A81948077", "AMAZON": "W0184081H"}
PROVEEDORES_UE = {"AMAZON": "LU20260743"}   # Amazon EU S.à r.l.: su IVA de Luxemburgo (ventanilla única, ventas de vendedores de fuera de la UE)

def proveedor_conocido(text: str, mi_nif: str = "") -> tuple[str, str] | None:
    """(nombre, NIF) si el documento es de un proveedor conocido (telecos, eléctricas, Amazon): su NIF está impreso, o
    no hay otro NIF válido ajeno y la marca está en la cabecera, en su web/correo (www.jazztel.com) o aparece 2+ veces
    (las facturas de telecos empiezan con los datos del cliente y no siempre imprimen su CIF en la 1ª página).
    Una simple mención («vendido por X, operado por Amazon», «instalación router Movistar» en mi factura) no cuenta."""
    nifs = nifs_texto(text)
    for nombre, nif in PROVEEDORES.items():
        if nif in nifs: return nombre.title(), nif
    if any(n != limpia(mi_nif) and nif_valido(n) for n in nifs): return None   # otra empresa/persona real: no es su factura
    t = text.upper()
    cabecera = "\n".join([l for l in t.splitlines() if l.strip()][:5])
    plano = re.sub(r"[\s.-]", "", t)
    vendedor = re.search(r"(?:VENDIDO POR|SOLD BY|VENDEDOR)\s*:?\s*([^\n]+)", t)   # marketplace: vende otro, aunque se lea mal su CIF
    otro_vende = vendedor and not any(nombre in vendedor.group(1) for nombre in PROVEEDORES)
    for nombre, nif in PROVEEDORES_UE.items():   # solo su IVA europeo impreso; o vende un tercero de fuera de la UE y «el IVA ha sido declarado por Amazon»
        if nif in plano and (re.search(rf"IVA HA SIDO DECLARADO POR {nombre}", t) or (nombre in cabecera and not otro_vende)):
            return nombre.title(), nif
    if otro_vende: return None
    for nombre, nif in PROVEEDORES.items():
        if nombre in cabecera or re.search(rf"(?:WWW\.|@){nombre}\.|\b{nombre}\.(?:COM|ES)\b", t) or t.count(nombre) >= 2:
            return nombre.title(), nif
    return None

def ticket_sin_receptor(text: str, d: dict) -> bool:
    """Factura simplificada / ticket que no nombra al cliente: en texto, la palabra y como mucho un NIF (el del emisor);
    en imagen, emisor leído y ningún receptor."""
    if text:
        t = text.upper()
        return any(k in t for k in ("SIMPLIFICADA", "TICKET")) and len(nifs_texto(text)) <= 1
    return bool(limpia(d.get("emisor_nif"))) and not limpia(d.get("receptor_nif"))

TICKET_MOTIVO = "ticket sin tu NIF: revisa si es gasto del negocio (su IVA solo se deduce con factura a tu nombre)"
TICKET_NEGOCIO = "ticket sin tu NIF: gasto del negocio"
TICKET_PERSONAL = "ticket sin tu NIF: no es del negocio"

def ticket_a_gasto(d: dict) -> float:
    """Business expense from a ticket without the client's NIF: its VAT can't be deducted, so it goes into the cost
    (base = what was paid, VAT 0). Returns the VAT that was folded in."""
    iva = round(float(d.get("iva") or 0), 2)
    d["base"], d["iva"] = round(float(d.get("total") or 0) + abs(float(d.get("irpf") or 0)), 2), 0.0
    d.pop("iva_desglose", None)
    return iva

def nota_iva_ticket(iva: float) -> str:
    return f"; IVA {iva:.2f} € no deducible, sumado al gasto".replace(".", ",") if abs(iva) > 0.004 else ""

def confianza_ticket(d: dict) -> float:
    """confianza() of a NIF-less ticket from a supplier the user already confirmed: the receptor checks don't apply."""
    ch, pesos = checks(d), {k: v for k, v in PESOS.items() if k not in ("receptor_nif", "nifs_distintos")}
    s = sum(v for k, v in pesos.items() if ch[k]) / sum(pesos.values())
    if "iva_desglose" in d and not d["iva_desglose"]: s -= 0.1
    return round(max(s, 0.0), 2)

def otro_nif(text: str, mi_nif: str) -> str:
    """Primer NIF de 9 caracteres del texto distinto del del autónomo ('' si no hay)."""
    for n in re.findall(NIF_RE, text.upper()):
        n = limpia(n)
        if n != mi_nif and len(n) == 9: return n
    return ""

from difflib import SequenceMatcher

def huella(text: str) -> str:
    """Plantilla del documento: primeras líneas sin cifras (para comparar parecido)."""
    lineas = [l.strip().upper() for l in text.splitlines() if l.strip()]
    fijas = [re.sub(r"[\d.,/€-]+", "", l) for l in lineas[:15]]
    return "\n".join(fijas)

def parecido(a: str, b: str) -> float:
    """Similitud 0-1 entre las plantillas de dos textos."""
    return SequenceMatcher(None, huella(a), huella(b)).ratio()


def nifs_texto(text: str) -> list[str]:
    """NIFs normalizados de 9 caracteres en orden de aparición, sin repetir."""
    vistos = []
    for n in re.findall(NIF_RE, text.upper()):
        n = limpia(n)
        if len(n) == 9 and n not in vistos: vistos.append(n)
    return vistos

def tipo_por_posicion(ruta: Path, mi_nif: str) -> str | None:
    """PDF: si mi NIF y otro están en la misma línea, el de la izquierda es el emisor. 'ingreso'/'gasto'/None."""
    if ruta.suffix.lower() != ".pdf": return None
    with pdfplumber.open(ruta) as pdf:
        pos = []
        for w in pdf.pages[0].extract_words():
            if not w.get("upright", True): continue   # texto girado: ni columnas ni orden de lectura
            n = limpia(w["text"])
            if len(n) == 9 and re.fullmatch(r"[A-Z]?\d{7,8}[A-Z]?", n):
                pos.append((n, w["top"], w["x0"]))
        texto = texto_pagina(pdf.pages[0]).lower()
    if any(k in texto for k in ETQ_VENDE): return None   # marketplace: comprador a la izquierda, vendedor a la derecha
    mio = [p for p in pos if p[0] == mi_nif]
    otro = [p for p in pos if p[0] != mi_nif]
    if not mio or not otro: return None
    m = mio[0]
    o = next((p for p in otro if abs(p[1] - m[1]) < 15), None)
    if not o: return None
    return "ingreso" if m[2] < o[2] else "gasto"

NO_FACTURA = ["contrato", "préstamo", "prestamo", "prestamista", "prestatario", "reunidos",
              "arrendamiento", "presupuesto", "modelo 303", "modelo 130", "carta de pago",
              "nómina", "nomina", "extracto", "certificado"]
SI_FACTURA = ["factura", "invoice", "ticket", "recibo", "fra."]
TITULO_NO_FACTURA = ["presupuesto", "albarán", "albaran", "nota de entrega", "pedido", "proforma", "newsletter",
                     "boletín", "boletin", "quote", "oferta"]
FRASES_NO_FACTURA = ["no es una factura", "no es factura", "no válida como factura", "no valida como factura",
                     "sin validez fiscal", "factura proforma"]

def no_es_factura(text: str, nombre: str = "") -> str | None:
    """Devuelve motivo (str) si parece no-factura, si no None."""
    t = (nombre + "\n" + (text or "")[:1500]).lower()
    frases = [k for k in FRASES_NO_FACTURA if k in t]
    if frases: return "posible no-factura (" + ", ".join(frases[:3]) + ")"
    titulo = next((l.strip().lower() for l in (text or "").splitlines() if l.strip()), "")
    tit = [k for k in TITULO_NO_FACTURA if k in titulo]
    if tit: return "posible no-factura (título: " + ", ".join(tit[:3]) + ")"
    hits = [k for k in NO_FACTURA if k in t]
    if hits and not any(k in t[:300] for k in SI_FACTURA):
        return "posible no-factura (" + ", ".join(hits[:3]) + ")"
    return None

NIEGA_FACTURA = ["no es una factura", "no es factura", "no válida como factura", "no valida como factura",
                 "no válido como factura", "no valido como factura", "factura proforma"]
MARCA_FACTURA = re.compile(r"\b(?:factura|fra|invoice)\b\.?\s*(?:n[º°o](?![a-z])|n[uú]m|no\.|number|#|:|simplificada|rectificativa|completa)|"
                           r"\b(?:n[º°o]|n[uú]m(?:ero)?)\.?\s*(?:de\s+)?(?:factura|fra)\b", re.I)
TITULO_NO_FACTURA_RE = re.compile(r"\b(?:presupuesto|albar[aá]n|nota de entrega|pedido|proforma|newsletter|bolet[ií]n|quote|oferta|"
                                  r"n[oó]mina|extracto|contrato|certificado)\b", re.I)
MOTIVO_NO_FACTURA = "no es una factura"

def archivar_no_factura(text: str, d: dict) -> str | None:
    """Motivo when the document is certainly NOT an invoice, so it is filed in 'No son facturas' without asking; None when
    in doubt (it goes to review). Only the text layer counts (never the file name or what the model guessed), and any invoice
    mark wins: an invoice number label, 'factura simplificada/rectificativa'... A real invoice filed away here would be a
    silent error, so each signal needs its own guard:
    - it says so ('no es una factura', 'factura proforma', 'no válida como factura') and has no invoice-number label;
    - its title is a quote, delivery note, order, newsletter... and the word 'factura'/'invoice' appears nowhere else;
    - contract, payslip, statement... words, never 'factura'/'ticket'/'recibo', and the amounts don't look like an invoice."""
    if not (text or "").strip(): return None
    t = text.lower()
    limpio = t
    for f in NIEGA_FACTURA: limpio = limpio.replace(f, " ")
    if MARCA_FACTURA.search(limpio): return None
    niega = [f for f in NIEGA_FACTURA if f in t]
    if niega: return f"{MOTIVO_NO_FACTURA} ({niega[0]})"
    titulo = next((l.strip() for l in text.splitlines() if l.strip()), "")
    m = TITULO_NO_FACTURA_RE.search(titulo)
    if m and not re.search(r"\b(?:factura|fra|invoice)\b", limpio): return f"{MOTIVO_NO_FACTURA} (título: {m.group(0).lower()})"
    hits = [k for k in NO_FACTURA if k in t[:1500]]
    parece = checks(d)["numero"] and cuadra_ok(float(d.get("base") or 0), float(d.get("iva") or 0), float(d.get("total") or 0), d.get("irpf"), recargo=d.get("recargo") or None) \
        and abs(float(d.get("iva") or 0)) > 0.004
    if hits and not any(k in t for k in SI_FACTURA) and not parece: return f"{MOTIVO_NO_FACTURA} ({hits[0]})"
    return None

DOC_FACTURA = ("factura", "factura_simplificada")
DOC_ALIAS = {"ticket": "factura_simplificada", "simplificada": "factura_simplificada", "factura_proforma": "proforma",
             "nota_de_entrega": "albaran", "extracto_bancario": "extracto", "rectificativa": "factura", "factura_rectificativa": "factura",
             **dict.fromkeys(("carta", "newsletter", "boletin", "contrato", "publicidad"), "otro")}   # qwen answers these outside the list
DOC_ETIQUETA = {"factura_simplificada": "ticket", "albaran": "albarán", "nomina": "nómina", "otro": "otro documento"}
VOTO_SEGURO = 0.9   # doc_conf from which the AI's vote counts as sure

def voto_ia(d: dict) -> tuple[str, float] | None:
    """The AI's vote on what the document is (doc_type / doc_conf of the first reading, see config.voto_ia_no_factura):
    (one of llm.DOC_TIPOS, confidence 0-1), or None when either is missing or garbage: no vote."""
    t, c = d.get("doc_type"), d.get("doc_conf")
    if not isinstance(t, str): return None
    t = re.sub(r"[\s\-]+", "_", _norm(t).strip().lower())
    t = DOC_ALIAS.get(t, t)
    if t not in llm.DOC_TIPOS or isinstance(c, bool): return None
    try:
        pct = isinstance(c, str) and "%" in c
        c = float(c.replace("%", "").replace(",", ".").strip()) if isinstance(c, str) else float(c)
    except (TypeError, ValueError):
        return None
    if c != c or c < 0: return None   # NaN
    if pct or c > 1: c /= 100   # 0-100 scale
    return (t, round(c, 3)) if c <= 1 else None

def senales_factura(d: dict, text: str, leidos: tuple = ()) -> list[str]:
    """Signs that the document IS an invoice whatever the AI voted; any of them stops the AI alone from filing it in
    'No son facturas' (voto_no_factura). leidos = (emisor_nif, receptor_nif) as the model read them: clasificar() rewrites
    them afterwards. A photo without text layer always has one: what the AI guessed on a photo is never enough."""
    s = []
    if not (text or "").strip(): s.append("sin texto")
    if checks(d)["numero"] or "numero" in str(d.get("doble_lectura") or ""): s.append("número de factura")
    leidos = {n for n in (limpia(x) for x in leidos) if n and n != "SINNIF"}
    if len(leidos) >= 2 or len(nifs_texto(text or "")) >= 2: s.append("NIF de emisor y receptor")
    if num(d.get("base")) and cuadra_ok(num(d.get("base")), num(d.get("iva")), num(d.get("total")), num(d.get("irpf")), recargo=d.get("recargo") or None):
        s.append("base + IVA = total")
    limpio = (text or "").lower()
    for f in NIEGA_FACTURA: limpio = limpio.replace(f, " ")
    if MARCA_FACTURA.search(limpio) or re.search(r"\b(?:factura|fra|invoice|ticket|recibo)\b", limpio): s.append("dice factura/ticket")
    return s

def voto_no_factura(arch: str | None, nf: str | None, voto: tuple[str, float] | None, senales: list[str]) -> tuple[str | None, str | None]:
    """Combines the 'No son facturas' rules (arch = archivar_no_factura, nf = no_es_factura) with the AI's vote (voto_ia).
    Returns the new (arch, nf):
    - the rules file it and the AI is sure it IS an invoice -> not filed: to review (nf), saying both;
    - the rules file it otherwise (the AI agrees, is unsure or did not vote) -> filed, as before;
    - the rules don't file it, the AI is sure it is NOT one and nothing looks like an invoice (senales_factura) -> filed;
    - anything else -> unchanged. A real invoice must never be filed: the AI alone files nothing with an invoice sign."""
    if not voto: return arch, nf
    tipo, conf = voto
    seguro = conf >= VOTO_SEGURO
    if arch:
        if seguro and tipo in DOC_FACTURA:
            det = re.search(r"\((.+)\)\s*$", arch)
            return None, f"posible no-factura ({det.group(1) if det else arch}), pero la IA la lee como {DOC_ETIQUETA.get(tipo, tipo)}"
        return arch, nf
    if seguro and tipo not in DOC_FACTURA and not senales:
        return f"{MOTIVO_NO_FACTURA} (la IA lo lee como {DOC_ETIQUETA.get(tipo, tipo)})", nf
    return arch, nf

LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"

def aplicar_qr(d: dict, q: dict, tipo: str, mi_nif: str, mi_nombre: str = "") -> tuple[str, list[str]]:
    """Official QR (VeriFactu / TicketBAI, read with core.qr): its issuer NIF, number, date and total come from the issuer's
    billing system, so they win over what was read. Also settles income vs expense (the issuer is me or not).
    Returns (type, corrected fields)."""
    cambios = []
    if q.get("numero") and _sin_signos(q["numero"]) != _sin_signos(d.get("numero")): d["numero"] = q["numero"]; cambios.append("número")
    if q.get("fecha") and (_fecha(d.get("fecha")) is None or _fecha(d.get("fecha")).date().isoformat() != q["fecha"]):
        d["fecha"] = q["fecha"]; cambios.append("fecha")
    if q.get("total") is not None and abs(num(d.get("total")) - q["total"]) > 0.011: d["total"] = q["total"]; cambios.append("total")
    qn, mio = limpia(q.get("emisor_nif")), limpia(mi_nif)
    if qn and qn == mio:   # la emití yo: ingreso
        if tipo != "ingreso" or limpia(d.get("emisor_nif")) != mio:
            otro = next((n for n in (limpia(d.get("emisor_nif")), limpia(d.get("receptor_nif"))) if n and n != mio), "")
            _ingreso(d, mio, otro, mi_nombre); cambios.append("tipo") if tipo != "ingreso" else None; tipo = "ingreso"
    elif qn:
        if limpia(d.get("emisor_nif")) != qn: d["emisor_nif"] = qn; cambios.append("NIF del emisor")
        if tipo == "ingreso": d["receptor_nif"] = mio; tipo = "gasto"; cambios.append("tipo")
    d["qr"] = q.get("fuente")
    return tipo, cambios


def _ingreso(d: dict, mi_nif: str, otro: str, mi_nombre: str) -> None:
    """Orienta una factura emitida por el cliente: emisor = yo, receptor = el otro NIF. Si el modelo había puesto al
    cliente como emisor, ese nombre pasa a receptor_nombre (antes se perdía al sobrescribirlo con el mío)."""
    previo = (d.get("emisor_nombre") or "").strip()
    if not (d.get("receptor_nombre") or "").strip() and previo and previo.lower() != (mi_nombre or "").strip().lower():
        d["receptor_nombre"] = previo
    d["emisor_nif"], d["receptor_nif"], d["emisor_nombre"] = mi_nif, otro, mi_nombre or previo or ""


def nif_valido(x) -> bool:
    """Valida DNI, NIE y CIF (dígito/letra de control)."""
    n = limpia(x)
    if re.fullmatch(r"\d{8}[A-Z]", n):
        return LETRAS_DNI[int(n[:8]) % 23] == n[8]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", n):
        return LETRAS_DNI[int(str("XYZ".index(n[0])) + n[1:8]) % 23] == n[8]
    if re.fullmatch(r"[ABCDEFGHJKLMNPQRSUVW]\d{7}[0-9A-J]", n):
        d = n[1:8]
        par = sum(int(d[i]) for i in (1, 3, 5))
        imp = sum(sum(divmod(int(d[i]) * 2, 10)) for i in (0, 2, 4, 6))
        ctrl = (10 - (par + imp) % 10) % 10
        return n[8] in (str(ctrl), "JABCDEFGHI"[ctrl])
    return False

def nif_mal_leido(x) -> bool:
    """Tiene forma de NIF/CIF/NIE o de NIF-IVA de la UE pero no pasa el dígito de control: casi siempre una cifra mal leída
    (foto, talonario a mano, escaneo malo). Un identificador de fuera de la UE con otra forma no cuenta."""
    n = limpia(x)
    return bool(n) and n != "SINNIF" and bool(re.fullmatch(NIF_FORMA_RE, n)) and not nif_factura_valido(n)

def vats_ue_texto(text: str) -> list[str]:
    """NIF-IVA válidos de otros países de la UE en el texto (proveedor intracomunitario), en orden y sin repetir."""
    vistos = []
    for m in re.findall(VAT_UE_RE, (text or "").upper()):
        n = limpia(m)
        if n not in vistos and nif_factura_valido(n): vistos.append(n)
    return vistos

def nif_factura_valido(x) -> bool:
    """NIF de la otra parte de una factura: español válido o NIF-IVA de otro país de la UE (DE…, FR…, IE…: proveedor
    intracomunitario) con su dígito de control comprobado por python-stdnum."""
    if nif_valido(x): return True
    n = limpia(x)
    if n.startswith("ES"): return False
    try:
        from stdnum.eu import vat
        return bool(vat.is_valid(n))
    except ImportError:   # sin la librería: solo el formato
        return bool(re.fullmatch(r"(AT|BE|BG|CY|CZ|DE|DK|EE|EL|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK|XI)[0-9A-Z]{8,12}", n))

def _fecha(x):
    if not x: return None
    s = str(x).strip()
    f = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) \
        else pd.to_datetime(s, dayfirst=True, errors="coerce")
    return None if pd.isna(f) else f

def cuadra_ok(base: float, iva: float, total: float, irpf: float = 0.0, tol: float = 0.02, recargo=None) -> bool:
    """True si base+IVA = total, o base+IVA−IRPF = total, o lo mismo sumando el recargo de equivalencia.
    Si no se pasa recargo y el IVA es de un solo tipo (21/10/4), se prueba el 5,2 % / 1,4 % / 0,5 % de esa base.
    El 5,2 no es un tipo de IVA: solo entra como recargo, y solo si la ecuación sin él no cuadra."""
    if _ecuacion(base, iva, total, irpf, 0, tol): return True
    extras = []
    if recargo not in (None, ""):
        e = abs(num(recargo))
        if e: extras.append(e if float(base or 0) >= 0 else -e)
    inf = recargo_de_tipo_unico(float(base or 0), float(iva or 0))
    if inf and inf not in extras: extras.append(inf)
    return any(_ecuacion(base, iva, total, irpf, e, tol) for e in extras)

def checks(d: dict) -> dict[str, bool]:
    """Comprobaciones individuales usadas por confianza()."""
    base, iva, total = (float(d.get(k) or 0) for k in ("base", "iva", "total"))
    f = _fecha(d.get("fecha")); hoy = pd.Timestamp.now().normalize()
    en, rn = limpia(d.get("emisor_nif")), limpia(d.get("receptor_nif"))
    return {
        "numero": str(d.get("numero") or "").strip().lower() not in ("", "none", "null"),
        "emisor_nif": nif_factura_valido(en),
        "receptor_nif": nif_factura_valido(rn),
        "nifs_distintos": bool(en) and bool(rn) and en != rn,
        "fecha": f is not None and pd.Timestamp(config.scan_desde()) <= f <= hoy,
        "cuadra": cuadra_ok(base, iva, total, d.get("irpf"), recargo=d.get("recargo") or None),
        "tipo_iva": (base != 0 and any(abs(iva / base * 100 - t) <= 0.5 for t in (0, 4, 10, 21))) or bool(d.get("iva_desglose")),
    }

PESOS = {"numero": .15, "emisor_nif": .15, "receptor_nif": .15, "nifs_distintos": .10,
         "fecha": .15, "cuadra": .15, "tipo_iva": .15}

_NOMBRE_HUECO = re.compile(r"A COMPLETAR|NOMBRE (DEL? )?(CLIENTE|EMPRESA|PROVEEDOR)|RAZON SOCIAL DEL|TU EMPRESA|NOMBRE Y APELLIDOS|"
                           r"^(N/?A|N\.A\.|NONE|NULL|NAN|DESCONOCIDO|UNKNOWN|SIN NOMBRE|CLIENTE|EMPRESA|PROVEEDOR|[X\-_.?* ]+)$")

def nombre_valido(s) -> bool:
    """¿Es un nombre de verdad? Fuera los huecos de plantilla y lo que el modelo pone cuando no lo encuentra («N/A»,
    «NOMBRE DEL CLIENTE (A COMPLETAR…)», «XXXX»)."""
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper().strip()
    if len(t) < 2 or not re.search(r"[A-Z]", t): return False
    from core.formatos import con_marcas
    return not (_NOMBRE_HUECO.search(t) or con_marcas(t))

def limpiar_nombres(d: dict) -> None:
    """Vacía los nombres que no son nombres: mejor «Sin nombre» por revisar que un hueco de plantilla como cliente."""
    for k in ("emisor_nombre", "receptor_nombre"):
        if (d.get(k) or "").strip() and not nombre_valido(d[k]): d[k] = ""

def confianza(d: dict, cuadra: bool | None = None, tipo: str | None = None) -> float:
    """0-1: suma de pesos de las comprobaciones superadas; 'revisar' limitado a 0.3. Con tu NIF ausente del documento o
    sin un nombre real de la otra parte, nunca pasa sola (por debajo de core.datos.CONF_MIN)."""
    s = sum(PESOS[k] for k, ok in checks(d).items() if ok)
    if "iva_desglose" in d and not d["iva_desglose"]: s -= 0.1      # desglose de IVA no cuadra / no disponible
    s = max(s, 0.0)
    if d.get("sin_mi_nif"): s = min(s, 0.5)
    if tipo in ("ingreso", "gasto") and not nombre_valido(d.get("receptor_nombre" if tipo == "ingreso" else "emisor_nombre")):
        s = min(s, 0.7)   # la otra parte sin nombre (o con un hueco de plantilla): que lo mire alguien
    if any(nif_mal_leido(d.get(k)) for k in ("emisor_nif", "receptor_nif")): s = min(s, 0.6)   # una cifra mal leída: que lo mire alguien
    if tipo == "revisar": s = min(s, 0.3)
    return round(s, 2)

MOTIVO_DUP = "emisor = receptor (NIF duplicado)"

def reglas_nif(d: dict, tipo: str) -> str:
    """Regla dura emisor==receptor -> revisar; nota si algún NIF no pasa checksum. Devuelve tipo."""
    en, rn = limpia(d.get("emisor_nif")), limpia(d.get("receptor_nif"))
    if en and en == rn:
        d["motivo"] = MOTIVO_DUP
        return "revisar"
    malos = [k for k, n in (("emisor", en), ("receptor", rn)) if n and n != "SINNIF" and not nif_factura_valido(n)]
    for k in malos:
        nota = f"NIF {k} no pasa checksum"
        if nota not in (d.get("motivo") or ""):
            d["motivo"] = ((d.get("motivo") or "") + "; " + nota).lstrip("; ")
    return tipo

# Notas internas de cómo se decidió el tipo: no son un problema y no se le enseñan al usuario.
_NOTAS_METODO = ("posición del nif", "bloque emisor/receptor", "proveedor conocido", "emisor/receptor leídos en la imagen",
                 "factura electrónica", "doble lectura", "corregido con el qr", "segunda lectura coincide", "emisor/receptor leídos",
                 "según tus correcciones")

def motivo_usuario(motivo: str, tipo: str, emisor_nif: str = "", receptor_nif: str = "") -> str:
    """El motivo guardado («posición del NIF; NIF receptor no pasa checksum») en palabras para el usuario: sin las notas
    del método y diciendo de quién es el NIF que falla y cuál es. Vacío si no queda nada que contar."""
    out = []
    for p in (x.strip() for x in str(motivo or "").split(";")):
        if not p or p.lower().startswith(_NOTAS_METODO): continue
        m = re.fullmatch(r"NIF (emisor|receptor) no pasa checksum", p)
        if m:
            emisor = m.group(1) == "emisor"
            nif = (emisor_nif if emisor else receptor_nif) or ""
            quien = ("tuyo" if emisor else "del cliente") if tipo == "ingreso" else ("del proveedor" if emisor else "tuyo") \
                if tipo == "gasto" else ("del emisor" if emisor else "del receptor")
            p = (f"El NIF {quien}{f' ({nif})' if nif else ''} no es válido (no cuadra su letra o dígito de control): revisa si "
                 "está mal escrito en la factura o lo hemos leído mal.")
        elif p.lower().startswith("segunda lectura difiere:"):
            p = "Al leerla dos veces no coinciden: " + p.split(":", 1)[1].strip() + ". Compruébalo en el original."
        elif p == MOTIVO_DUP:
            p = "El emisor y el receptor tienen el mismo NIF."
        else:
            p = p[0].upper() + p[1:]
        out.append(p.rstrip(".") + ".")
    return " ".join(out)

import unicodedata
ETQ_EMISOR = ("emisor", "emitida por", "emitido por", "de:", "from", "proveedor", "vendedor", "vendido por", "facturado por",
              "remitente", "issuer", "seller", "sold by")
ETQ_RECEPTOR = ("cliente", "facturar a", "facturado a", "facturada a", "dirección de facturación", "direccion de facturacion",
                "destinatario", "bill to", "billed to", "receptor", "para:", "customer", "sold to",   # marketplaces: «Vendido por» / «Facturado a»
                "datos de facturaci", "datos del cliente", "datos de cliente", "datos cliente",
                "client", "facture a", "facturé à", "adresse de facturation", "destinataire", "kunde", "rechnungsempf",
                "rechnungsadresse", "intestatario")   # 'client' también cubre 'cliente'/'clienti': proveedores de la UE
ETQ_VENDE = ("vendido por", "sold by", "vendedor", "seller")   # en línea con el nombre: solo vale esa línea
ETQ_CUENTA = ("titular", "abonado", "tomador", "domiciliaci", "pasaporte", "cups", "periodo facturado", "periodo de facturaci")
# recibos de teléfono, luz, agua, seguros: mis datos van arriba (ventana del sobre) y no son la cabecera del emisor

def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", s)

def tipo_por_bloque(text: str, mi_nif: str, mi_nombre: str = "") -> str | None:
    """Regla determinista: el NIF/nombre del autónomo en bloque emisor (cabecera o tras Emisor/De/From/Proveedor)
    y no en bloque receptor (Cliente/Facturar a/Destinatario/Bill to) -> ingreso; al revés -> gasto; si no, None."""
    if not text: return None
    nif, nom = limpia(mi_nif), _norm(mi_nombre).strip()
    cabecera = not any(k in text.lower() for k in ETQ_CUENTA)
    bloque, hay_etq, en = None, False, {"emisor": False, "receptor": False}
    for i, linea in enumerate(text.splitlines()):
        low = linea.lower()
        e = any(k in low for k in ETQ_EMISOR); r = any(k in low for k in ETQ_RECEPTOR)
        if e and r: bloque = None; hay_etq = True; continue      # etiquetas lado a lado: ambiguo
        if e: bloque, hay_etq = "emisor", True
        elif r: bloque, hay_etq = "receptor", True
        cabecera = cabecera and not hay_etq and i < 8
        actual = bloque or ("emisor" if cabecera else None)      # cabecera = emisor
        if e and any(k in low for k in ETQ_VENDE) and re.search(r"(vendido por|sold by|vendedor|seller)\W*\w", low):
            bloque = None   # «Vendido por X» (Amazon): la columna izquierda que sigue es la del comprador
        otros = [x for x in nifs_texto(linea) + vats_ue_texto(linea) if x != nif]   # 'TVA FR…' del proveedor arriba
        plano = limpia(linea); n = _norm(linea)
        mio = (nif and nif in plano) or (nom and len(nom) > 4 and nom in n)
        if cabecera and otros and not mio: cabecera = False      # otro NIF antes que el mío: la cabecera es suya
        if not actual or not mio: continue
        if otros and nif in plano: continue                      # dos columnas fundidas en una línea: no decide
        en[actual] = True
    if en["emisor"] and not en["receptor"]: return "ingreso"
    if en["receptor"] and not en["emisor"]: return "gasto"
    return None

def tipo_por_lectura(d: dict, mi_nif: str, mi_nombre: str = "") -> str | None:
    """Foto o escaneo (sin texto): el modelo de imagen ya leyó quién emite y quién recibe. Mi NIF de emisor y otro NIF
    válido de receptor -> ingreso; al revés -> gasto. Si el nombre leído del otro lado es el mío, se contradice: None."""
    mio, nom = limpia(mi_nif), _norm(mi_nombre).strip()
    en, rn = limpia(d.get("emisor_nif")), limpia(d.get("receptor_nif"))
    es_yo = lambda k: bool(nom) and len(nom) > 4 and _norm(d.get(k)).strip() == nom
    if en == mio and rn and rn != mio and nif_factura_valido(rn) and not es_yo("receptor_nombre"): return "ingreso"
    if rn == mio and en and en != mio and nif_factura_valido(en) and not es_yo("emisor_nombre"): return "gasto"
    return None

def nif_modelo_otro(d: dict, mi_nif: str) -> str:
    """NIF del modelo (emisor o receptor) que no sea el del autónomo."""
    for k in ("emisor_nif", "receptor_nif"):
        n = limpia(d.get(k))
        if n and n != limpia(mi_nif) and n != "SINNIF": return n
    return ""

def clasificar(d: dict, mi_nif: str, text: str = "", negocio: str = "", ruta: Path | None = None, mi_nombre: str = "") -> str:
    """Decide 'ingreso' o 'gasto' (proveedor conocido > posición del NIF > bloque emisor/receptor > LLM) y fija emisor/receptor en d."""
    nifs = nifs_texto(text) if text else []
    otro = next((n for n in nifs if n != mi_nif), "")
    if not otro and text:  # NIF mal impreso (p.ej. 8 caracteres): mejor eso que duplicar el mío
        otro = next((limpia(n) for n in re.findall(NIF_RE, text.upper())
                     if limpia(n) != mi_nif and len(limpia(n)) >= 8), "")

    if not otro and text:  # proveedor de otro país de la UE: su NIF-IVA (IE3668997OH, FR32831871942)
        otro = next((n for n in vats_ue_texto(text) if n != mi_nif), "")
    if not otro:  # imágenes o texto sin otro NIF: usa el del modelo que no sea el mío
        otro = nif_modelo_otro(d, mi_nif)

    p = proveedor_conocido(text, mi_nif) if text else None
    if p:
        d["emisor_nombre"], d["emisor_nif"], d["receptor_nif"] = p[0], p[1], mi_nif
        d["motivo"] = "proveedor conocido"
        return "gasto"

    pos = tipo_por_posicion(ruta, mi_nif) if ruta else None
    blq = tipo_por_bloque(text, mi_nif, mi_nombre)
    if pos and blq and pos != blq: pos = blq = None   # las dos reglas se contradicen: que lo lea el modelo
    if pos:
        d["motivo"] = "posición del NIF"
        if pos == "ingreso":
            _ingreso(d, mi_nif, otro, mi_nombre)
        else:
            d["emisor_nif"], d["receptor_nif"] = otro or "Sin NIF", mi_nif
        return pos

    if blq:
        d["motivo"] = "bloque emisor/receptor"
        if blq == "ingreso":
            _ingreso(d, mi_nif, otro, mi_nombre)
        else:
            d["emisor_nif"], d["receptor_nif"] = otro or "Sin NIF", mi_nif
        return blq

    lado = tipo_por_lectura(d, mi_nif, mi_nombre)
    if lado and text:   # con texto, solo si los dos NIF que leyó la IA están en el documento: así no decide con uno inventado
        from core.prefiltro import lleva_nif
        if not all(lleva_nif(text, d.get(k)) for k in ("emisor_nif", "receptor_nif")): lado = None
    if lado:   # la primera lectura ya dice quién emite y quién recibe: sin otra llamada a la IA para decidirlo
        d["motivo"] = "emisor/receptor leídos en la imagen" if not text else "emisor/receptor leídos en el documento"
        if lado == "ingreso": _ingreso(d, mi_nif, otro, mi_nombre)
        else: d["emisor_nif"], d["receptor_nif"] = otro or "Sin NIF", mi_nif
        return lado

    r = decidir_llm(text or json.dumps(d), mi_nif, negocio, mi_nombre)
    d["motivo"] = r.get("motivo", "")
    if r.get("tipo") == "ingreso":
        _ingreso(d, mi_nif, otro, mi_nombre)
        return "ingreso"
    d["emisor_nif"] = otro or "Sin NIF"
    d["receptor_nif"] = mi_nif
    return "gasto"