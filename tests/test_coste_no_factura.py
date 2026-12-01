"""Lo que no es factura no debe pagar la lectura completa.

El prefiltro tira nóminas, extractos, presupuestos, albaranes y contratos cuando no hay señales
de factura. La criba barata solo dice «no» si no hay número de factura, base e IVA ni ticket.
La memoria del remitente es por cuenta: tres no-facturas y se salta; restaurar lo olvida.
"""
import os as _os
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

_os.environ["DATABASE_URL"] = ""
_os.environ["FACTURAS_TESTING"] = "1"
import sys
sys.path.insert(0, os_path := str(Path(__file__).resolve().parents[1]))
os = _os
from core import correo_filtro, ia_documentos, prefiltro
from core.db import connect, init_db

YO = "12345678Z"
FACT = ("FACTURA F-2026-15\nFecha 01/02/2026\nProveedor SL CIF B12345674\nCliente NIF {nif}\n"
        "Base imponible 100,00\nIVA 21% 21,00\nTOTAL 121,00 EUR\n")


def _db():
    p = tempfile.mkdtemp()
    ruta = str(Path(p) / "t.db")
    os.environ["FACTURAS_DB"] = ruta
    c = init_db(connect(ruta))
    c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana', ?)", (YO,))
    c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (2, 'Bea', '99999999R')")
    c.commit()
    return c


class PrefiltroNoFactura(unittest.TestCase):
    def test_factura_real_no_se_descarta(self):
        for nif in (YO, "12.345.678-Z", "ES12345678Z"):
            self.assertIsNone(prefiltro.decidir(FACT.format(nif=nif), YO))
        self.assertIsNone(prefiltro.decidir(FACT.format(nif=YO), YO, paginas=9))   # factura larga
        self.assertIsNone(prefiltro.decidir(
            "FACTURA SIMPLIFICADA Bar Pepe B12345674 2 cafés TOTAL 3,20 EUR IVA incluido", YO))
        self.assertIsNone(prefiltro.decidir("", YO))
        # «contrato» al pie, con número de factura: se lee
        self.assertIsNone(prefiltro.decidir(FACT.format(nif=YO) + "\nSegún el contrato marco de 2024.", YO))

    def test_no_factura_clara_sale_gratis(self):
        nomina = ("NOMINA enero 2026\nTrabajador NIF 12345678Z\nDevengos varios conceptos del mes\n"
                  "sin cuota de IVA ni numero de factura en este recibo de salarios " + "x" * 20)
        self.assertEqual(prefiltro.decidir(nomina, YO)[0], "no_parece_factura")
        extra = ("EXTRACTO de cuenta\nTitular 12345678Z\nMovimientos del trimestre sin IVA " + "y" * 30)
        self.assertEqual(prefiltro.decidir(extra, YO)[0], "no_parece_factura")
        # parece factura (dice FACTURA y hay un importe) y lleva el NIF, pero es un presupuesto sin total ni base
        lejos = ("PRESUPUESTO\nCliente NIF 12345678Z\n" + (" " * 20) +
                 "FACTURA a emitir mas adelante por un trabajo pendiente sin base ni impuesto" + (" " * 40) + "100,00")
        self.assertTrue(prefiltro.parece_factura(lejos))
        self.assertFalse(prefiltro.senales_factura(lejos))
        self.assertEqual(prefiltro.decidir(lejos, YO)[0], "no_parece_factura")
        albaran = "ALBARAN 44\nEntrega de 3 bultos a Juan\nSin precios ni impuestos en este documento de transporte " + "z" * 10
        self.assertEqual(prefiltro.decidir(albaran, YO)[0], "no_parece_factura")
        self.assertEqual(prefiltro.decidir("Newsletter de octubre: novedades y eventos para darte de baja aqui " + "n" * 20, YO)[0], "no_parece_factura")

    def test_presupuesto_con_base_e_iva_no_se_tira(self):
        """Base + IVA es señal: aunque diga presupuesto, lo lee la IA."""
        t = ("PRESUPUESTO P-9\nCliente NIF 12345678Z\nBase imponible 100,00\nIVA 21,00\nTOTAL 121,00\n")
        self.assertTrue(prefiltro.senales_fuertes(t))
        self.assertIsNone(prefiltro.decidir(t, YO))

    def test_nif_y_total_sin_base_puede_llegar_a_la_criba(self):
        t = ("PRESUPUESTO\nCliente NIF 12345678Z\nTOTAL 121,00 euros por el trabajo descrito hoy sin numero\n")
        self.assertTrue(prefiltro.senales_factura(t))
        self.assertFalse(prefiltro.senales_fuertes(t))
        self.assertIsNone(prefiltro.decidir(t, YO))


class Criba(unittest.TestCase):
    def test_no_llama_si_hay_senales_fuertes(self):
        from core import criba
        with mock.patch.dict(os.environ, {"CRIBA_BARATA": "1"}):
            with mock.patch("core.llm.extraer", side_effect=AssertionError("no debe llamar")) as ex:
                self.assertEqual(criba.juzgar_texto(FACT.format(nif=YO)) if hasattr(criba, "juzgar_texto") else "si", "si")
                # por el texto, sin fichero: senales fuertes → ni siquiera pregunta
                self.assertTrue(prefiltro.senales_fuertes(FACT.format(nif=YO)))
                ex.assert_not_called()

    def test_no_descarta_la_lectura_completa_si_dice_no_con_senales(self):
        from core import criba
        with mock.patch.dict(os.environ, {"CRIBA_BARATA": "1"}):
            with mock.patch("core.llm.extraer", return_value={"es": "no"}) as ex:
                self.assertFalse(criba.descartar_texto(FACT.format(nif=YO)))
                ex.assert_not_called()

    def test_nif_y_total_tampoco_se_cree_un_no(self):
        from core import criba
        t = ("PRESUPUESTO\nCliente NIF 12345678Z\nIVA incluido\nTOTAL 121,00 euros por el trabajo descrito hoy\n")
        with mock.patch.dict(os.environ, {"CRIBA_BARATA": "1"}):
            with mock.patch("core.llm.extraer", return_value={"es": "no"}) as ex:
                self.assertEqual(criba.juzgar_texto(t), "si")
                self.assertFalse(criba.descartar_texto(t))
                ex.assert_not_called()

    def test_no_en_texto_sin_senales_ahorra_la_lectura(self):
        """Parece factura (palabra + importe + NIF) pero no hay señales: la criba dice no y no se lee entero."""
        import config
        from core import pipeline as P
        from reportlab.pdfgen import canvas
        c = _db()
        tmp = Path(os.environ["FACTURAS_DB"]).parent
        f = tmp / "gmail_aabbccdd_nota.pdf"
        cv = canvas.Canvas(str(f))
        for i, linea in enumerate((
            "NOTA INTERNA del equipo de esta semana",
            "Cliente NIF 12345678Z",
            "Se comento la FACTURA durante la reunion semanal del proyecto largo",
            "El coste orientativo queda anotado aparte 100,00 euros sin desglose",
        )):
            cv.drawString(40, 800 - 20 * i, linea)
        cv.save()
        with mock.patch.dict(os.environ, {"CRIBA_BARATA": "1", "STORAGE": "local", "FACTURAS_DB": os.environ["FACTURAS_DB"]}), \
             mock.patch.object(config, "DATOS_DIR", tmp / "datos"), \
             mock.patch.object(config, "SYNC_DIR", tmp / "datos" / "sync"), \
             mock.patch("core.llm.extraer", return_value={"es": "no"}) as ex, \
             mock.patch.object(P, "leer", side_effect=AssertionError("lectura completa")):
            r = P.procesar(f, c, 1, contar=False)
        self.assertEqual(r, "descartada")
        self.assertEqual(ex.call_count, 1)
        fila = c.execute("SELECT etapa, llamadas, codigo FROM ia_documentos WHERE cliente_id=1").fetchone()
        self.assertEqual(fila[0], "criba")
        self.assertEqual(fila[2], "no_parece_factura")

    def test_imagen_sin_texto_solo_pregunta_una_vez(self):
        from PIL import Image
        from core import criba
        p = Path(tempfile.mkdtemp()) / "scan.png"
        Image.new("RGB", (600, 800), "white").save(p)
        with mock.patch.dict(os.environ, {"CRIBA_BARATA": "1"}):
            with mock.patch("core.llm.extraer", return_value={"es": "no"}) as ex:
                self.assertTrue(criba.descartar(p))
                self.assertEqual(ex.call_count, 1)


class Remitente(unittest.TestCase):
    def test_tres_veces_y_otra_cuenta_no_lo_ve(self):
        c = _db()
        self.assertFalse(ia_documentos.omitir_remitente(1, "News <news@tienda.test>", c))
        for _ in range(3):
            ia_documentos.anotar_remitente(1, "news@tienda.test", c)
        self.assertTrue(ia_documentos.omitir_remitente(1, "News <news@tienda.test>", c))
        self.assertFalse(ia_documentos.omitir_remitente(2, "news@tienda.test", c))   # otra cuenta
        self.assertIsNone(correo_filtro.motivo("news@tienda.test", "Factura 9", "scan.pdf"))
        self.assertEqual(correo_filtro.antes_de_bajar(1, "news@tienda.test", "Hola", "scan.pdf")[0], "remitente_habitual")
        self.assertIsNone(correo_filtro.antes_de_bajar(1, "news@tienda.test", "Tu factura", "scan.pdf"))
        ia_documentos.olvidar_remitente(1, "news@tienda.test", c)
        self.assertFalse(ia_documentos.omitir_remitente(1, "news@tienda.test", c))

    def test_asunto_de_publicidad_no_se_baja_pero_una_factura_si(self):
        self.assertEqual(correo_filtro.motivo("boletin@x.test", "Newsletter de octubre", "foto.pdf")[0], "no_parece_factura")
        self.assertIsNone(correo_filtro.motivo("no-reply@empresa.test", "Tu documento", "factura_15.pdf"))
        self.assertIsNone(correo_filtro.motivo("no-reply@empresa.test", "Factura marzo", "adjunto.pdf"))

    def test_restaurar_olvida_el_remitente(self):
        import config
        from core import no_detectadas as N
        c = _db()
        tmp = Path(os.environ["FACTURAS_DB"]).parent
        ia_documentos.anotar_remitente(1, "news@tienda.test", c)
        ia_documentos.anotar_remitente(1, "news@tienda.test", c)
        ia_documentos.anotar_remitente(1, "news@tienda.test", c)
        self.assertTrue(ia_documentos.omitir_remitente(1, "news@tienda.test", c))
        with mock.patch.dict(os.environ, {"STORAGE": "local", "FACTURAS_DB": os.environ["FACTURAS_DB"]}), \
             mock.patch.object(config, "DATOS_DIR", tmp / "datos"), \
             mock.patch.object(config, "SYNC_DIR", tmp / "datos" / "sync"):
            nid = N.registrar_descartado(1, "gmail", "boletin.pdf", "No parece una factura.", "no_parece_factura",
                                         data=b"%PDF-1.4 x", remitente="news@tienda.test")
            with mock.patch.object(N, "ingerir_pipeline", return_value={"factura_id": 1, "estado": "ok"}), \
                 mock.patch("core.pipeline.guardar_para_revisar", return_value=1), \
                 mock.patch("core.pipeline.marcar_para_revisar"):
                N.restaurar(1, nid)
        self.assertFalse(ia_documentos.omitir_remitente(1, "news@tienda.test"))

    def test_saltar_el_correo_no_suma_el_remitente(self):
        """La publicidad ni se baja ni cuenta como las tres veces: no hay copia que restaurar."""
        from integrations.google_sync import _salto_correo
        c = _db()
        r = _salto_correo(1, "boletin@x.test", "Newsletter de octubre", "foto.pdf", "gmail")
        self.assertEqual(r[0], "no_parece_factura")
        self.assertFalse(ia_documentos.omitir_remitente(1, "boletin@x.test", c))
        self.assertEqual(c.execute("SELECT COUNT(*), SUM(coste) FROM ia_documentos WHERE cliente_id=1").fetchone()[0], 1)
        _salto_correo(1, "boletin@x.test", "Newsletter de octubre", "foto.pdf", "gmail")
        self.assertEqual(c.execute("SELECT COUNT(*) FROM ia_documentos WHERE cliente_id=1").fetchone()[0], 1)


class CorreoImap(unittest.TestCase):
    def test_el_nombre_de_factura_sigue_guardandose(self):
        """Un adjunto que se llama factura no se salta por el asunto."""
        self.assertIsNone(correo_filtro.antes_de_bajar(1, "prov@example.com", "Factura 123", "factura_123.pdf"))


if __name__ == "__main__":
    unittest.main()
