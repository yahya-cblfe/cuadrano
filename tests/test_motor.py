import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import sys as _sys; from pathlib import Path as _P; _sys.path.insert(0, str(_P(__file__).resolve().parents[1]))   # raíz del proyecto
import unittest
from core.motor import num, cuadra_ok, confianza, tipo_por_bloque, nif_modelo_otro, totales_impresos, desglose_valido, aplicar_impresos, proveedor_conocido, ticket_sin_receptor

class TestNum(unittest.TestCase):
    def test_casos(self):
        casos = {"2.800,00": 2800.0, "2.800,00 €": 2800.0, "1.234.567,89": 1234567.89, "2,800.00": 2800.0,
                 "588,00": 588.0, "3,388": 3.388, "2.800": 2800.0, "1.234.567": 1234567.0, "2.8": 2.8,
                 "12.50": 12.5, "726.00 €": 726.0, "€ 1 234,56": 1234.56, "-50,00": -50.0, "": 0.0,
                 None: 0.0, "None": 0.0, "null": 0.0, 42: 42.0, 3.5: 3.5, "0": 0.0, "21,00%".replace("%",""): 21.0}
        for x, v in casos.items():
            with self.subTest(x=x): self.assertAlmostEqual(num(x), v)

class TestNumRaro(unittest.TestCase):
    """Formatos que devuelven algunos modelos locales: nunca deben romper el proceso."""
    def test_desglose_como_texto_u_objeto(self):
        self.assertAlmostEqual(num("{'21%':1266.49'10%':602.04}"), 1868.53)
        self.assertAlmostEqual(num({"21%": "1.266,49", "10%": 602.04}), 1868.53)
        self.assertAlmostEqual(num(["10,00", 5]), 15.0)
        cuadro = [{"tipo": "21%", "base": "172,55 €", "cuota": "36,24 €"}, {"tipo": "10%", "base": "2.296,30 €", "cuota": "229,63 €"}]
        self.assertAlmostEqual(num(cuadro), 265.87)   # qwen2.5vl devuelve el cuadro de IVA en 'iva': la suma de las cuotas
    def test_texto_ilegible(self):
        self.assertEqual(num("n/a"), 0.0)
        self.assertAlmostEqual(num("aprox 12,50 €"), 12.5)

class TestIRPF(unittest.TestCase):
    def test_cuadra(self):
        self.assertTrue(cuadra_ok(1919.12, 403.02, 2034.27, 287.87))
        self.assertTrue(cuadra_ok(1919.12, 403.02, 2034.27, -287.87))
        self.assertTrue(cuadra_ok(600, 126, 726))
        self.assertTrue(cuadra_ok(600, 126, 726, 90))          # sin retención aplicada
        self.assertFalse(cuadra_ok(600, 126, 700, 0))
        self.assertFalse(cuadra_ok(600, 126, 636.05, 90))
        self.assertTrue(cuadra_ok(600, 126, 636.01, 90))
        self.assertFalse(cuadra_ok(0, 0, 0))
    def test_confianza_irpf(self):
        d = dict(numero="1", fecha="2025-06-01", emisor_nif="12345678Z", receptor_nif="B12345674",
                 base=1000, iva=210, irpf=150, total=1060)
        self.assertEqual(confianza(d), 1.0)
        d["irpf"] = 0; self.assertLess(confianza(d), 1.0)

NIF, NOM = "12345678Z", "Pepa Pérez Gil"
class TestBloque(unittest.TestCase):
    def test_ingreso_etiquetas(self):
        t = "FACTURA\nNº 1\nEmisor: Pepa Perez Gil\nNIF: 12345678Z\nCliente: Hotel Sol SL\nNIF/CIF: B12345674\nTOTAL 10"
        self.assertEqual(tipo_por_bloque(t, NIF, NOM), "ingreso")
    def test_gasto_etiquetas(self):
        t = "FACTURA\nEmisor: Viveros SL\nNIF: B12345674\nFacturar a: Pepa Pérez Gil\nNIF 12345678-Z"
        self.assertEqual(tipo_por_bloque(t, NIF, NOM), "gasto")
    def test_cabecera(self):
        t = "PEPA PÉREZ GIL\n12345678Z\nFactura 7\nBill to: Hotel Sol SL B12345674"
        self.assertEqual(tipo_por_bloque(t, NIF, NOM), "ingreso")
    def test_marketplace(self):   # «Vendido por» / «Facturado a»: mi NIF en las primeras líneas no me hace emisor
        t = "Factura\nPedido nº 405-11\nVendido por: Herramientas SL - CIF B12345674\nNº ES-1\nFacturado a: Pepa Pérez Gil - NIF 12345678Z"
        self.assertEqual(tipo_por_bloque(t, NIF, NOM), "gasto")
    def test_ambiguo(self):
        t = "Emisor            Cliente\nPepa Pérez Gil    Hotel Sol\n12345678Z   B12345674"
        self.assertIsNone(tipo_por_bloque(t, NIF, NOM))
        self.assertIsNone(tipo_por_bloque("", NIF, NOM))
    def test_nif_modelo_otro(self):
        self.assertEqual(nif_modelo_otro({"emisor_nif": "12345678Z", "receptor_nif": "B-12345674"}, NIF), "B12345674")
        self.assertEqual(nif_modelo_otro({"emisor_nif": "12345678Z", "receptor_nif": "12345678Z"}, NIF), "")

MIXTA = """FACTURA
SUBTOTAL T1: 815.20 € TOTAL T1: 979.22 €
SUBTOTAL T2: 735.00 € TOTAL T2: 889.35 €
Comentarios SUBTOTAL: 1,828.60 €
IVA: 10.00% 88.60 € 8.86 €
21.00% 1,740.00 € 365.40 €
IRPF: -
TOTAL: 2,202.86 €"""
class TestImpresos(unittest.TestCase):
    def test_mixta(self):
        r = totales_impresos(MIXTA)
        self.assertEqual((r["base"], r["iva"], r["total"], r["irpf"]), (1828.6, 374.26, 2202.86, 0.0))
        self.assertEqual(sorted(r["desglose"]), [(10, 88.6, 8.86), (21, 1740.0, 365.4)])
    def test_simple_es_irpf(self):
        t = "Base imponible: 1.919,12 €\nIVA 21%: 403,02 €\nRetención IRPF 15%: -287,87 €\nTOTAL: 2.034,27 €"
        r = totales_impresos(t)
        self.assertEqual((r["base"], r["iva"], r["irpf"], r["total"]), (1919.12, 403.02, 287.87, 2034.27))
        self.assertEqual(r["desglose"], [(21, 1919.12, 403.02)])
    def test_prefiere_impresos(self):
        d = aplicar_impresos({"base": 1835.0, "iva": 410.71, "total": 2239.31, "irpf": 0}, MIXTA)
        self.assertEqual((d["base"], d["iva"], d["total"]), (1828.6, 374.26, 2202.86))
        self.assertEqual(d["iva_desglose"], [{"tipo": 21, "base": 1740.0, "cuota": 365.4}, {"tipo": 10, "base": 88.6, "cuota": 8.86}])
        self.assertIn("importes impresos", d["motivo_importes"])
    def test_sin_texto_tipo_unico(self):
        d = aplicar_impresos({"base": 100.0, "iva": 21.0, "total": 121.0, "irpf": 0}, "")
        self.assertEqual(d["iva_desglose"], [{"tipo": 21, "base": 100.0, "cuota": 21.0}])
    def test_desglose_no_cuadra(self):
        self.assertIsNone(desglose_valido([(21, 100, 21), (10, 50, 5)], 160, 26))
        self.assertIsNone(desglose_valido([(7, 100, 7)], 100, 7))
        d = aplicar_impresos({"base": 100.0, "iva": 17.0, "total": 117.0, "irpf": 0}, "")
        self.assertIsNone(d["iva_desglose"])
        base = dict(numero="1", fecha="2025-06-01", emisor_nif="12345678Z", receptor_nif="B12345674", base=100, iva=21, total=121)
        self.assertLess(confianza(dict(base, iva_desglose=None)), confianza(dict(base, iva_desglose=[{"tipo": 21}])))

from core.motor import limpia, nifs_texto, no_es_factura, pagina_factura
class TestHard(unittest.TestCase):
    def test_dni_sin_cero(self):
        self.assertEqual(limpia("8234761W"), "08234761W")
        self.assertEqual(limpia("12345678Z"), "12345678Z")
        self.assertEqual(limpia("1234567A"), "1234567A")          # letra no cuadra: no se toca
    def test_cif_guion_y_prefijo(self):
        self.assertIn("G94856234", nifs_texto("NIF: G9485623-4"))
        self.assertIn("B12345674", nifs_texto("VAT ID: ESB12345674"))
    def test_rectificativa_signos(self):
        t = "Base imponible: -1.598,68 €\nIVA 21%: -335,72 €\nRetención IRPF 15%: 239,80 €\nTOTAL: -1.694,60 €"
        r = totales_impresos(t)
        self.assertEqual((r["base"], r["iva"], r["total"]), (-1598.68, -335.72, -1694.60))
        d = aplicar_impresos({"base": 1598.68, "iva": 335.72, "irpf": 239.8, "total": 1694.6}, t)
        self.assertEqual((d["base"], d["iva"], d["irpf"], d["total"]), (-1598.68, -335.72, -239.8, -1694.6))
        self.assertTrue(cuadra_ok(d["base"], d["iva"], d["total"], d["irpf"]))
    def test_desglose_negativo(self):
        r = totales_impresos("Base imponible: -400,00 €\nIVA 21%   -300,00 €   -63,00 €\nIVA 10%   -100,00 €   -10,00 €\nTOTAL: -473,00 €")
        self.assertEqual(r["iva"], -73.0)
    def test_no_factura_titulo_y_frases(self):
        self.assertTrue(no_es_factura("ALBARÁN Nº 22\nFactura a fin de mes\nCliente: X"))
        self.assertTrue(no_es_factura("FACTURA PROFORMA Nº 1\nTOTAL 10"))
        self.assertTrue(no_es_factura("NEWSLETTER OCTUBRE\nfactura tus servicios"))
        self.assertIsNone(no_es_factura("FACTURA\nNº pedido: 77\nAlbarán: 12\nTOTAL: 10"))
    def test_multipagina(self):
        class P:
            def __init__(s, t): s.t = t
            def extract_text(s): return s.t
        class Pdf: pages = [P("FACTURA\nFecha: 01/02/2026\nNIF: 12345678Z\nCIF B12345674\nlinea"), P("Base imponible: 10\nIVA 21%: 2,10\nTOTAL: 12,10")]
        self.assertIn("TOTAL: 12,10", pagina_factura(Pdf()))

class TestCuotasPorTipo(unittest.TestCase):
    """Invoices that print only one cuota per rate ('VAT 21%: 118.22 €' + 'VAT 10%: 354.23 €'), no base per rate."""
    EN = ("INVOICE F0018\nItem Qty Price VAT Amount\nDiferencial 40A 4 554.93 € 10% 2,219.72 €\nGasoil 1 562.97 € 21% 562.97 €\n"
          "Alquiler plataforma 4 330.65 € 10% 1,322.60 €\nSubtotal: 4,105.29 €\nVAT 21%: 118.22 €\nVAT 10%: 354.23 €\nTOTAL: 4,577.74 €")
    ES = ("FACTURA\nGasoil 1 172,55 € 21% 172,55 €\nGasoil 5 459,26 € 10% 2.296,30 €\nBase imponible: 2.468,85 €\n"
          "IVA 21%: 36,24 €\nIVA 10%: 229,63 €\nTOTAL: 2.734,72 €")

    def test_ingles_bases_de_las_lineas(self):
        r = totales_impresos(self.EN)
        self.assertEqual((r["base"], r["iva"], r["total"]), (4105.29, 472.45, 4577.74))
        self.assertEqual(r["desglose"], [(21, 562.97, 118.22), (10, 3542.32, 354.23)])
        d = aplicar_impresos({"base": 4105.29, "iva": 472.45, "total": 4577.74}, self.EN)
        self.assertEqual(len(d["iva_desglose"]), 2)

    def test_espanol_y_sin_tipo_en_las_lineas(self):
        self.assertEqual(totales_impresos(self.ES)["desglose"], [(21, 172.55, 36.24), (10, 2296.3, 229.63)])
        r = totales_impresos(self.ES.replace("10% 2.296,30", "2.296,30"))   # bases deducidas de cuota / tipo
        self.assertEqual((r["iva"], round(sum(b for _, b, _ in r["desglose"]), 2)), (265.87, 2468.85))

    def test_cuotas_que_no_cuadran_no_se_usan(self):
        r = totales_impresos(self.ES.replace("IVA 10%: 229,63", "IVA 10%: 129,63"))   # no suma con base y total
        self.assertNotIn("iva", r)
        r = totales_impresos(self.ES + "\nTotal IVA: 300,00 €")   # 'Total IVA' impreso distinto de la suma
        self.assertNotIn("iva", r)

    def test_miles_en_ingles_en_los_totales(self):
        self.assertIn(4577.74, totales_impresos("Grand total 4,577.74 €")["totales"])

    def test_foto_usa_el_cuadro_de_la_segunda_lectura(self):
        d = {"base": 2468.85, "iva": 265.87, "total": 2734.72, "cuadro_leido": [(21, 172.55, 36.24), (10, 2296.3, 229.63)]}
        self.assertEqual(len(aplicar_impresos(d, "")["iva_desglose"]), 2)
        d = {**d, "cuadro_leido": [(21, 172.55, 36.24)]}                      # no suma: no vale
        self.assertIsNone(aplicar_impresos(d, "")["iva_desglose"])
        d = {"base": 1989.09, "iva": 417.71, "total": 2406.80, "cuadro_leido": [(21, 417.71, 417.71)]}   # mal copiado: tipo único
        self.assertEqual(aplicar_impresos(d, "")["iva_desglose"], [{"tipo": 21, "base": 1989.09, "cuota": 417.71}])

from core.motor import rectificativa, signo_irpf
class TestRectificativa(unittest.TestCase):
    def test_detecta_y_referencia(self):
        self.assertEqual(rectificativa("FACTURA RECTIFICATIVA\nNº R-1\nRectifica a la factura F0123 (devolución)"), (True, "F0123"))
        self.assertEqual(rectificativa("FACTURA\nFactura rectificada: 2025/77.\nTOTAL: 10"), (True, "2025/77"))
        self.assertEqual(rectificativa("CREDIT NOTE\nOriginal invoice no. INV-9"), (True, "INV-9"))
        self.assertEqual(rectificativa("ABONO Nº 5\nTOTAL -10"), (True, None))
        self.assertEqual(rectificativa("", -12.1), (True, None))
        self.assertEqual(rectificativa("FACTURA\nTOTAL: 121", 121), (False, None))
    def test_signo_irpf(self):
        self.assertEqual(signo_irpf({"base": -100, "total": -106, "irpf": 15})["irpf"], -15)
        self.assertEqual(signo_irpf({"base": 100, "total": 106, "irpf": -15})["irpf"], 15)
        self.assertTrue(cuadra_ok(-100, -21, -106, -15))
        self.assertFalse(cuadra_ok(-100, -21, -150, -15))
        self.assertFalse(rectificativa("FACTURA\nNº 3\nForma de pago: abono en cuenta\nTOTAL: 50", 50)[0])

from integrations.google_sync import imagen_valida, imagen_inline
class TestFiltroImagenes(unittest.TestCase):
    def test_inline(self):
        self.assertTrue(imagen_inline({"headers": [{"name": "Content-ID", "value": "<a@b>"}]}))
        self.assertFalse(imagen_inline({"headers": [{"name": "Content-Disposition", "value": "attachment"}]}))
    def test_logo_inline_pequeno(self):
        self.assertFalse(imagen_valida(True, 8 * 1024))                  # descartado antes de descargar
        self.assertFalse(imagen_valida(True, 60 * 1024, 220, 70))        # grande en bytes pero tipo firma
    def test_foto_inline_grande(self):
        self.assertTrue(imagen_valida(True, 250 * 1024))
        self.assertTrue(imagen_valida(True, 250 * 1024, 1240, 1754))
    def test_adjunto_sin_palabras_clave(self):
        self.assertTrue(imagen_valida(False, 12 * 1024))                 # adjuntos: no hay filtro de tamaño
        self.assertTrue(imagen_valida(False, 200 * 1024, 1000, 1400))
        self.assertFalse(imagen_valida(False, 20 * 1024, 380, 160))      # firma adjunta

class TestProveedorConocido(unittest.TestCase):
    MIO = "28842104N"
    def test_nif_impreso(self):
        txt = "Factura\nVodafone España S.A.U.\nCIF A80907397\nCliente 28842104N"
        self.assertEqual(proveedor_conocido(txt, self.MIO)[1], "A80907397")
    def test_cabecera_sin_otro_nif(self):
        self.assertEqual(proveedor_conocido("IBERDROLA CLIENTES\nFactura de luz\nTitular NIF 28842104N", self.MIO)[1], "A95758389")
    def test_mencion_no_cuenta(self):   # vendedor de marketplace: «operado por Amazon» no lo convierte en Amazon
        txt = "Factura\nVendido por: Herramientas Pro Online S.L. - CIF B66666666\nNIF 28842104N\nMarketplace operado por Amazon EU"
        self.assertIsNone(proveedor_conocido(txt, self.MIO))
    def test_factura_teleco_sin_su_cif(self):   # Jazztel: datos del cliente arriba, sin CIF de Jazztel, un código con forma de DNI
        txt = ("F A C T U R A\nJORDI DEL RIU\nCuenta nº: 37759458\nFactura nº: S11/5929818847\nNIF: 08960243-H\nDirección\n"
               "811510954 Internet + Línea Jazztel 21,4463\nPuede consultar sus tarifas en www.jazztel.com\n21890028-A")
        self.assertEqual(proveedor_conocido(txt, "08960243H")[1], "A82009812")
    def test_mi_factura_que_menciona_teleco(self):   # mi ingreso por instalar un router Movistar sigue siendo mío
        txt = "FACTURA 2026-7\nJuan Pérez NIF 28842104N\nCliente: Bar Sol S.L. B00000000\nInstalación router Movistar"
        self.assertIsNone(proveedor_conocido(txt, self.MIO))

class TestTotalesTeleco(unittest.TestCase):
    """Factura de Jazztel: 'IVA [21%]', 'Sub Total a pagar' (base + IVA), 'Total a pagar' con cuotas de móviles y,
    en el detalle de llamadas, 'Total 13 llamadas' (un recuento, no un importe)."""
    T = ("Base Imponible Exenta 0,0000 €\nBase Imponible 46,7483 €\nIVA [21%] 9,8172 €\nSub Total a pagar 56,57 €\n"
         "Cuota dispositivo 13 de 24 2,9995 €\nTotal a pagar 64,06 €\nTotal 13 llamadas 0h 08m 18s 0,0000 €")
    def test_recuento_no_es_total(self):
        from core.motor import totales_impresos
        self.assertNotEqual(totales_impresos("Base imponible 46,75\nTotal 13 llamadas").get("total"), 13)
    def test_iva_entre_corchetes_y_subtotal(self):
        d = aplicar_impresos({"base": 46.0, "iva": 0.0, "irpf": 0, "total": 13.0}, self.T)
        self.assertEqual((round(d["base"], 2), round(d["iva"], 2), d["total"]), (46.75, 9.82, 56.57))
    def test_no_inventa_iva_imposible(self):   # total impreso que no casa con ningún tipo de IVA: no se usa
        d = aplicar_impresos({"base": 46.75, "iva": 9.82, "irpf": 0, "total": 56.57}, "Base imponible 46,75 €\nTotal: 13,00 €")
        self.assertEqual((d["iva"], d["total"]), (9.82, 56.57))

class TestNifFactura(unittest.TestCase):
    def test_ue(self):
        from core.motor import nif_factura_valido, nif_valido
        self.assertTrue(nif_factura_valido("DE811569869"))     # proveedor alemán (NIF-IVA)
        self.assertTrue(nif_factura_valido("FR40303265045"))
        self.assertFalse(nif_valido("DE811569869"))            # mi NIF (registro, Ajustes) sigue siendo español
        self.assertTrue(nif_factura_valido("B12345674"))
        self.assertFalse(nif_factura_valido("B66666666"))      # español con control erróneo
        self.assertFalse(nif_factura_valido("US123456789"))    # fuera de la UE

class TestTicket(unittest.TestCase):
    def test_texto_simplificada_un_nif(self):
        self.assertTrue(ticket_sin_receptor("Restaurant Can Roca\nCIF B00000000\nFACTURA SIMPLIFICADA Nº 7781\nTOTAL 38,50", {}))
    def test_texto_con_otro_receptor(self):   # tiene receptor (otra empresa): no es un ticket mío
        self.assertFalse(ticket_sin_receptor("FACTURA SIMPLIFICADA\nB00000000\nCliente A41022781", {}))
    def test_factura_normal(self):
        self.assertFalse(ticket_sin_receptor("FACTURA 12\nCIF B00000000\nTotal 100", {}))
    def test_imagen(self):
        self.assertTrue(ticket_sin_receptor("", {"emisor_nif": "A14688197", "receptor_nif": None}))
        self.assertFalse(ticket_sin_receptor("", {"emisor_nif": "A14688197", "receptor_nif": "A41022781"}))
        self.assertFalse(ticket_sin_receptor("", {"emisor_nif": None, "receptor_nif": None}))

class TestAmazon(unittest.TestCase):
    """Facturas de Amazon EU: cuadro de IVA con fila 'Total base cuota', línea de concepto con '21%' y precios con IVA,
    y solo su IVA de Luxemburgo impreso (corrección de factura, o venta de un vendedor de fuera de la UE)."""
    MIO = "28842104N"
    CABECERA = ("Factura\nAmazon EU S.à r.l. - 38 avenue John F. Kennedy, L-1855 Luxemburgo\n"
                "R.C.S. Luxemburgo: B 101818 • Número de Registro de IVA: LU20260743\n")
    CUADRO = "IVA % Precio total\n21% 123,96 € 26,03 €\nTotal 123,96 € 26,03 €\nTotal 149,99 €\n"
    def test_fila_suma_del_cuadro_no_es_total(self):
        r = totales_impresos(self.CUADRO + "Total pendiente 149,99 €")
        self.assertEqual((r["total"], r["iva"]), (149.99, 26.03))
    def test_fila_suelta_base_cuota(self):   # sin desglose leído antes: 'Total base cuota' sola en su línea
        self.assertNotEqual(totales_impresos("Total 123,96 € 26,03 €").get("total"), 123.96)
        self.assertEqual(totales_impresos("TOTAL 10,00 CAMBIO 2,10").get("total"), 10.0)   # ticket: sí es el total
    def test_linea_de_concepto_no_es_desglose(self):
        r = totales_impresos("IVA % P. Unitario Precio total\n1 74,34 € 21% 89,95 € 89,95 €\n21% 74,34 € 15,61 €\nTotal 89,95 €")
        self.assertEqual((r.get("desglose"), r["iva"]), ([(21, 74.34, 15.61)], 15.61))
    def test_correccion_solo_iva_luxemburgo(self):
        txt = (self.CABECERA + self.CUADRO + "Vendido por Amazon EU S.à r.l., Sucursal en España\nIVA LU20260743\n"
               "Número de la factura original LU00EJEMPLO\nDirección de facturación\nTest Hard NIF 28842104N")
        self.assertEqual(proveedor_conocido(txt, self.MIO), ("Amazon", "LU20260743"))
    def test_vendedor_fuera_ue_iva_declarado_por_amazon(self):
        txt = (self.CABECERA + "El IVA ha sido declarado por Amazon en el país de entrega\n" + self.CUADRO +
               "Vendido por EJEMPLO GADGETS (HK) LIMITED\nDirección de facturación\nTest Hard NIF 28842104N")
        self.assertEqual(proveedor_conocido(txt, self.MIO), ("Amazon", "LU20260743"))
    def test_vendedor_espanol_no_es_amazon(self):   # cálculo de IVA de Amazon para un vendedor español: factura suya
        txt = (self.CABECERA + "Vendido por Herramientas Ejemplo S.L.\nIVA ES B00000000\nDirección de facturación\nNIF 28842104N")
        self.assertIsNone(proveedor_conocido(txt, self.MIO))
        sin_cif = self.CABECERA + "Vendido por Herramientas Ejemplo S.L.\nDirección de facturación\nNIF 28842104N"
        self.assertIsNone(proveedor_conocido(sin_cif, self.MIO))   # aunque no se lea su CIF

class TestPlantillasReales(unittest.TestCase):
    """Maquetas de facturas reales (datos ficticios) en las que las reglas daban 'ingreso' sin preguntar a la IA."""
    MIO, NOM = "28842104N", "Test Hard"
    def test_amazon_vendedor_espanol_columnas_fundidas(self):   # «Vendido por X» a la derecha, mis datos a la izquierda
        t = ("Factura\nPagado\nVendido por Suministros Ejemplo del\nMediterráneo Online S.L.\nTEST HARD 28842104N IVA ESB12345674\n"
             "C/ Mayor 12\nDirección de facturación Dirección de envío Vendido por\nTest Hard 28842104N Test Hard 28842104N Suministros")
        self.assertIsNone(tipo_por_bloque(t, self.MIO, self.NOM))
        t = "Factura\nVendido por: Test Hard NIF 28842104N\nFacturado a: Hotel Sol SL B12345674"   # yo vendo en el marketplace
        self.assertEqual(tipo_por_bloque(t, self.MIO, self.NOM), "ingreso")
    def test_tienda_datos_de_facturacion(self):   # proveedor arriba sin etiqueta, luego «Datos de facturación» con mis datos
        t = "Tecnocomponentes Ejemplo SLU\nAvda Europa, 9\nCIF:B12345674\nFACTURA\nDatos de facturación\nNombre: Test Hard\nNIF/CIF: 28842104N"
        self.assertEqual(tipo_por_bloque(t, self.MIO, self.NOM), "gasto")
        sin_etiqueta = "Tecnocomponentes Ejemplo SLU\nCIF:B12345674\nFACTURA\nNombre: Test Hard\nNIF/CIF: 28842104N"
        self.assertIsNone(tipo_por_bloque(sin_etiqueta, self.MIO, self.NOM))   # su CIF antes que el mío: la cabecera es suya
    def test_recibo_teleco_mis_datos_arriba(self):   # ventana del sobre: mis datos en la cabecera, el CIF del operador al pie
        t = "F A C T U R A\nTEST HARD\nCuenta nº: 40718822\nNIF/CIF/Pasaporte/NIE/VAT: 28842104-N\nTitular:\nTEST HARD\nBase Imponible 42,15"
        self.assertIsNone(tipo_por_bloque(t, self.MIO, self.NOM))
    def test_pie_legal_girado(self):   # Orange/Jazztel: «CIF: A-82009812» en vertical se leía «40780700-A :FIC»
        import tempfile, pdfplumber
        from reportlab.pdfgen import canvas
        from core.motor import texto_pagina, nifs_texto
        with tempfile.TemporaryDirectory() as d:
            ruta = _P(d) / "girado.pdf"; c = canvas.Canvas(str(ruta))
            c.drawString(300, 780, "FACTURA Test Hard NIF 28842104N"); c.drawString(300, 760, "Base Imponible 42,15")
            for k, l in enumerate(["Fibra 600Mb + Fijo 25,6198", "Tarifa Movil 5G 60GB 8,2645", "Tarifa Linea adicional 8,2645",
                                   "IVA [21%] 8,8515", "Sub Total a pagar 51,00", "Total a pagar 55,50"]):
                c.drawString(300, 700 - 14 * k, l)
            c.saveState(); c.translate(20, 60); c.rotate(90); c.drawString(0, 0, "Operador Ejemplo S.A. CIF: A-82009812 Registro Mercantil"); c.restoreState()
            c.save()
            with pdfplumber.open(ruta) as pdf: t = texto_pagina(pdf.pages[0])
        self.assertIn("CIF: A-82009812", t)
        self.assertEqual(nifs_texto(t), ["28842104N", "A82009812"])
    def test_numero_con_texto_de_la_linea_de_arriba(self):   # qwen: «TERUEL-ESPAÑA B / 41» (provincia del cliente + número)
        from core.motor import numero_impreso
        t = "44001 - TERUEL\nNúmero Fecha Cliente TERUEL-ESPAÑA\nB / 41 14/10/2026 43011952 CIF/DNI: ES45678912S"
        self.assertEqual(numero_impreso("TERUEL-ESPAÑA B / 41", t), "B / 41")
        self.assertEqual(numero_impreso("B / 41", t), "B / 41")
        self.assertEqual(numero_impreso("B/41", t), "B/41")   # impreso con otros espacios: no se toca
        self.assertEqual(numero_impreso("FV 2026 001", "Serie FV\n2026 001"), "FV 2026 001")   # serie partida en dos líneas
        self.assertEqual(numero_impreso("TERUEL-ESPAÑA B / 41", ""), "TERUEL-ESPAÑA B / 41")   # foto: sin texto, sin regla

class TestRealistas(unittest.TestCase):
    """Fallos de las plantillas realistas (tools/gen_realistas.py) en el banco con qwen."""
    YO, NOM = "28842104N", "Jardinería Ribera SL"

    def test_base_con_el_tipo_delante(self):   # 'Base imponible 21 % 341,33': el 21 no es la base
        r = totales_impresos("Base imponible 21 % 341,33\nIVA 21 % 71,68\nTotal a pagar 413,01 €")
        self.assertEqual((r["base"], r["iva"], r["total"]), (341.33, 71.68, 413.01))
        self.assertEqual(totales_impresos("Base imponible (21%): 100,00\nIVA 21%: 21,00\nTOTAL: 121,00")["base"], 100.0)

    def test_una_base_por_tipo(self):
        r = totales_impresos("Base imponible 4 % 5.358,80\nIVA 4 % 214,35\nBase imponible 10 % 187,72\nIVA 10 % 18,77\n"
                             "Base imponible 21 % 2.141,12\nIVA 21 % 449,64\nTotal a pagar 8.370,40 €")
        self.assertEqual((r["base"], r["iva"]), (7687.64, 682.76))
        self.assertEqual(sorted(r["desglose"]), [(4, 5358.8, 214.35), (10, 187.72, 18.77), (21, 2141.12, 449.64)])

    def test_nif_mal_leido_no_se_aprueba_solo(self):
        from core.motor import nif_mal_leido
        d = {"numero": "1", "emisor_nif": self.YO, "receptor_nif": "36993563K", "fecha": "01/06/2026", "base": 100, "iva": 21, "total": 121}
        self.assertTrue(nif_mal_leido("36993563K")); self.assertTrue(nif_mal_leido("B29385555"))
        self.assertFalse(nif_mal_leido("61378369V")); self.assertFalse(nif_mal_leido("Sin NIF")); self.assertFalse(nif_mal_leido("GB123456789"))
        self.assertLess(confianza(d), 0.85)
        self.assertGreaterEqual(confianza({**d, "receptor_nif": "61378369V"}), 0.85)

    def test_proveedor_ue_con_su_nif_iva(self):
        from core.motor import clasificar
        fr = ("OUTILLAGE DURAND FACTURE N° FA58985\n12 rue des Forges, 69007 Lyon · TVA FR32831871942 Date : 01/06/2026\n"
              f"Client : {self.NOM} · N° TVA ES{self.YO}\nTotal HT : 123,84 € TVA 0 % Total TTC : 123,84 €")
        d = {}
        self.assertEqual(clasificar(d, self.YO, fr, mi_nombre=self.NOM), "gasto")
        self.assertEqual((d["emisor_nif"], d["receptor_nif"]), ("FR32831871942", self.YO))
        ie = f"Receipt\nPlanify Software Ltd · 2 Dock Road, Dublin · VAT IE3668997OH\nBill to: {self.NOM} · ES{self.YO}\nAmount paid: €49.00"
        d = {}
        self.assertEqual(clasificar(d, self.YO, ie, mi_nombre=self.NOM), "gasto"); self.assertEqual(d["emisor_nif"], "IE3668997OH")

    def test_foto_decide_por_lo_leido(self):   # el modelo de imagen leyó bien quién emite: el LLM de texto no le da la vuelta
        from core.motor import clasificar, tipo_por_lectura
        d = {"emisor_nombre": self.NOM, "emisor_nif": self.YO, "receptor_nombre": "Óscar Martín", "receptor_nif": "21909337C"}
        self.assertEqual(clasificar(d, self.YO, "", mi_nombre=self.NOM), "ingreso")
        self.assertEqual((d["emisor_nif"], d["receptor_nif"]), (self.YO, "21909337C"))
        g = {"emisor_nombre": "Ferretería Vallès SA", "emisor_nif": "B14525752", "receptor_nif": self.YO}
        self.assertEqual(tipo_por_lectura(g, self.YO, self.NOM), "gasto")
        self.assertIsNone(tipo_por_lectura({**d, "receptor_nombre": self.NOM}, self.YO, self.NOM))   # se contradice: que decida otra regla
        self.assertIsNone(tipo_por_lectura({"emisor_nif": self.YO, "receptor_nif": "36993563K"}, self.YO, self.NOM))   # NIF que no pasa control

if __name__ == "__main__": unittest.main()
