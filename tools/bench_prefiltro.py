"""Antes y después del filtro gratis, sin llamar a la IA.

Compara el prefiltro de antes (parece factura + NIF) con el de ahora (además, nómina, extracto,
presupuesto, albarán, contrato o catálogo si no hay señales de factura). No abre facturas.db ni
datos/ del proyecto: si existe datos/banco o datos/banco/regresion, solo los lee.

  python tools/bench_prefiltro.py

Sale con código 1 si alguna factura etiquetada pasa de «leer» a «descartar».
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import correo_filtro, prefiltro  # noqa: E402
from core.ia_limites import coste  # noqa: E402

YO = "12345678Z"
# Lectura completa ~3000 de entrada y 400 de salida. Criba de texto ~400/8. Criba de imagen 512 px ~800/8.
FULL = coste(3000, 400)
CRIBA_TEXTO = coste(400, 8)
CRIBA_IMG = coste(800, 8)

FACT = ("FACTURA F-2026-15\nFecha 01/02/2026\nProveedor SL CIF B12345674\nCliente NIF {nif}\n"
        "Base imponible 100,00\nIVA 21% 21,00\nTOTAL 121,00 EUR\n")


def decidir_antes(texto: str, nif: str, hoja: bool = False):
    """El prefiltro de f6da63e: sin la lista de no-facturas claras."""
    if not texto or len(texto.strip()) < prefiltro.MIN_TEXTO:
        return None
    if not prefiltro.parece_factura(texto, hoja):
        return ("no_parece_factura", prefiltro.MOTIVOS["no_parece_factura"])
    if prefiltro.lleva_nif(texto, nif):
        return None
    if prefiltro.es_ticket(texto):
        return None
    return prefiltro.motivo_sin_nif(prefiltro.otros_nifs(texto, nif))


def casos():
    """(etiqueta, nombre, texto, vacío). vacío = escaneo o foto sin capa de texto."""
    facturas = [
        ("factura", "factura con NIF", FACT.format(nif=YO), False),
        ("factura", "NIF con puntos", FACT.format(nif="12.345.678-Z"), False),
        ("factura", "NIF con ES", FACT.format(nif="ES12345678Z"), False),
        ("factura", "factura de 9 páginas", FACT.format(nif=YO), False),
        ("factura", "según contrato al pie", FACT.format(nif=YO) + "\nSegún el contrato marco de 2024.", False),
        ("factura", "ticket", "FACTURA SIMPLIFICADA Bar Pepe B12345674 2 cafés TOTAL 3,20 EUR IVA incluido", False),
        ("factura", "presupuesto con base e IVA",
         "PRESUPUESTO P-9\nCliente NIF 12345678Z\nBase imponible 100,00\nIVA 21,00\nTOTAL 121,00\n", False),
        ("factura", "NIF y total sin base",
         "PRESUPUESTO\nCliente NIF 12345678Z\nTOTAL 121,00 euros por el trabajo descrito hoy sin numero\n", False),
        ("factura", "escaneo sin texto", "", True),
    ]
    otras = [
        ("no", "nómina con importes",
         "RECIBO DE SALARIOS\nNOMINA enero 2026\nTrabajador NIF 12345678Z\nDevengos 1.500,00\nDeducciones 300,00\nLiquido 1.200,00\n", False),
        ("no", "extracto", "EXTRACTO de cuenta\nTitular 12345678Z\nMovimientos del trimestre sin IVA " + "y" * 30, False),
        ("no", "presupuesto sin total",
         "PRESUPUESTO\nCliente NIF 12345678Z\nFACTURA a emitir mas adelante por un trabajo pendiente " + (" " * 40) + "100,00", False),
        ("no", "albarán", "ALBARAN 44\nEntrega de 3 bultos\nSin precios ni impuestos en este documento de transporte " + "z" * 10, False),
        ("no", "contrato", "CONTRATO de arrendamiento\nPartes Ana 12345678Z y Bea\n" + ("clausula " * 15), False),
        ("no", "catálogo", "CATALOGO primavera\nNovedades de la temporada para el cliente 12345678Z " + "foto " * 20, False),
        ("no", "newsletter", "Newsletter de octubre: novedades y eventos para darte de baja aqui " + "n" * 20, False),
        ("no", "póliza", "POLIZA de responsabilidad\nTomador 12345678Z\nSin desglose de IVA en esta carta " + "p" * 20, False),
        ("no", "modelo 303", "MODELO 303\nDeclaracion trimestral del titular 12345678Z " + "casilla " * 12, False),
        ("no", "nota con pinta de factura",
         "NOTA INTERNA\nCliente NIF 12345678Z\nSe comento la FACTURA durante la reunion semanal del proyecto largo\n"
         "El coste orientativo queda anotado aparte 100,00 euros sin desglose\n", False),
        ("no", "escaneo sin texto", "", True),
    ]
    return facturas + otras


def camino(texto: str, vacio: bool, decision):
    if decision is not None:
        return "prefiltro"
    if vacio or not texto or len(texto.strip()) < prefiltro.MIN_TEXTO:
        return "criba_imagen"
    if prefiltro.senales_factura(texto):
        return "lectura"
    return "criba_texto"


def euros(via: str, *, criba_dice_no: bool) -> float:
    if via == "prefiltro":
        return 0.0
    if via == "lectura":
        return FULL
    if via == "criba_texto":
        return CRIBA_TEXTO if criba_dice_no else CRIBA_TEXTO + FULL
    return CRIBA_IMG if criba_dice_no else CRIBA_IMG + FULL


def medir(filas):
    """filas: etiqueta, nombre, viejo, nuevo, via_vieja, via_nueva."""
    no = [f for f in filas if f[0] == "no"]
    n = len(no) or 1
    antes = sum(0.0 if f[2] else FULL for f in no)
    # Lo que ya decide el texto, sin suponer lo que diría la criba.
    despues_solo_prefiltro = sum(0.0 if f[3] else FULL for f in no)
    # Si la criba responde «no» en lo que no tiene señales (es para eso). Las facturas no entran aquí.
    despues_con_criba = sum(euros(f[5], criba_dice_no=True) for f in no)
    sin_ia_antes = sum(1 for f in no if f[2])
    sin_ia_despues = sum(1 for f in no if f[3])
    return {
        "no": len(no),
        "eur_antes": antes / n,
        "eur_prefiltro": despues_solo_prefiltro / n,
        "eur_criba": despues_con_criba / n,
        "sin_ia_antes": sin_ia_antes / n,
        "sin_ia_despues": sin_ia_despues / n,
        "nuevas_gratis": sum(1 for f in no if f[2] is None and f[3] is not None),
        "criba": sum(1 for f in no if f[3] is None and f[5].startswith("criba")),
    }


def banco():
    """Si el banco real está en el disco, ninguna factura etiquetada pasa a descarte. Sin IA."""
    raiz = ROOT / "datos" / "banco"
    if not raiz.exists():
        return "datos/banco no está en este entorno (no se ha medido el corpus real)."
    man = raiz / "regresion" / "casos.json"
    perdidas = []
    if man.exists():
        data = json.loads(man.read_text(encoding="utf-8"))
        nif = (data.get("titular") or {}).get("nif") or ""
        for k in data.get("casos") or []:
            if (k.get("espera") or {}).get("estado") != "ok":
                continue
            src = raiz / "regresion" / k.get("archivo", "")
            if not src.exists():
                continue
            texto = prefiltro.texto_de(src) or ""
            viejo, nuevo = decidir_antes(texto, nif), prefiltro.decidir(texto, nif)
            if viejo is None and nuevo is not None:
                perdidas.append(k.get("nombre") or src.name)
    return "0 facturas del banco pasaron a descarte." if not perdidas else "MAL: " + ", ".join(perdidas)


def main():
    filas = []
    perdidas = []
    for etiqueta, nombre, texto, vacio in casos():
        viejo = None if vacio else decidir_antes(texto, YO)
        nuevo = None if vacio else prefiltro.decidir(texto, YO, paginas=9 if "9 páginas" in nombre else None)
        if etiqueta == "factura" and viejo is None and nuevo is not None:
            perdidas.append(nombre)
        if etiqueta == "factura" and nuevo is not None:
            perdidas.append(nombre + " (el filtro nuevo la tira)")
        filas.append((etiqueta, nombre, viejo, nuevo, camino(texto, vacio, viejo), camino(texto, vacio, nuevo)))
    m = medir(filas)
    print("Corpus sintético (sin llamar a la IA). Tarifas por defecto: 0,50 €/M entrada, 3 €/M salida.")
    print(f"Lectura completa {FULL:.6f} €   criba texto {CRIBA_TEXTO:.6f} €   criba imagen {CRIBA_IMG:.6f} €")
    print(f"No-facturas: {m['no']}")
    print(f"Antes:  {m['eur_antes']:.6f} € por no-factura, {m['sin_ia_antes'] * 100:.0f} % sin IA")
    print(f"Ahora (solo prefiltro, medido): {m['eur_prefiltro']:.6f} € por no-factura, "
          f"{m['sin_ia_despues'] * 100:.0f} % sin IA, {m['nuevas_gratis']} que antes pagaban la lectura")
    print(f"Ahora si la criba dice no en los {m['criba']} que no tienen señales: {m['eur_criba']:.6f} € por no-factura")
    print("Facturas etiquetadas que el filtro nuevo descarta:", len(perdidas))
    for etiqueta, nombre, viejo, nuevo, _, via in filas:
        if etiqueta != "no":
            continue
        marca = "gratis nuevo" if viejo is None and nuevo is not None else ("ya gratis" if nuevo else via)
        print(f"  {marca:16}  {nombre}")
    correos = [
        ("boletin@x.test", "Newsletter de octubre", "foto.pdf", True),
        ("no-reply@empresa.test", "Factura marzo", "adjunto.pdf", False),
        ("no-reply@empresa.test", "Tu documento", "factura_15.pdf", False),
        ("news@tienda.test", "Ofertas de la semana", "banner.pdf", True),
    ]
    saltados = [c for c in correos if correo_filtro.motivo(*c[:3])]
    print(f"Correo, antes de bajar (sin IA, 0 €): {len(saltados)}/{len(correos)} se saltan; "
          f"un no-reply con asunto o nombre de factura no.")
    print(banco())
    if perdidas:
        print("PERDIDAS:", ", ".join(perdidas))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
