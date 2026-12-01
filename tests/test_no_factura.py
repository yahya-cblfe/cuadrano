"""'No son facturas' (non-invoices filed on their own, 'Sí es una factura' brings them back) and the one-tap
'¿es del negocio?' for tickets without the client's NIF, remembered per supplier."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sqlite3, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import pipeline as P
from core.db import init_db
from core.motor import archivar_no_factura

MI_NIF = "08960243H"
PROV = "A73577256"   # emisor con NIF válido


def _db(path=":memory:"):
    c = sqlite3.connect(path); init_db(c)
    c.execute("INSERT INTO clientes (id, nombre, nif, negocio) VALUES (1, 'Ana Test', ?, 'diseño')", (MI_NIF,)); c.commit()
    return c


class Archivar(unittest.TestCase):
    D = {"numero": "", "base": 0, "iva": 0, "total": 0}

    def test_presupuesto_nomina_extracto(self):
        self.assertIn("presupuesto", archivar_no_factura("PRESUPUESTO 2026-14\nCliente: Ana\nTotal 100,00 €", self.D))
        self.assertIn("nómina", archivar_no_factura("NÓMINA SEPTIEMBRE\nEmpresa X\nLíquido a percibir 1.200,00", self.D))
        self.assertTrue(archivar_no_factura("Factura proforma\nImporte 50,00", self.D))

    def test_marca_de_factura_gana(self):
        self.assertIsNone(archivar_no_factura("PRESUPUESTO ACEPTADO\nFactura nº 12\nTotal 121,00", self.D))
        self.assertIsNone(archivar_no_factura("Presupuesto\nFACTURA N° 5\nBase 100,00 IVA 21,00 Total 121,00", self.D))
        self.assertIsNone(archivar_no_factura("Pedido 33\nFactura simplificada\nTotal 9,90", self.D))

    def test_sin_texto_nunca(self):   # fotos sin capa de texto: a revisar, nunca archivadas solas
        self.assertIsNone(archivar_no_factura("", self.D))


def _procesar(c, nombre, d, text):
    """procesar() with the reading mocked: d / text are what leer() would return."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / nombre; f.write_bytes(nombre.encode() + os.urandom(8))
        with mock.patch.object(P, "leer", return_value=(dict(d), text)), mock.patch.object(P, "leer_qr", return_value=None), \
             mock.patch.object(P, "clasificar", return_value="gasto"), mock.patch.object(P.storage, "guardar_fichero"):
            return P._procesar(f, c, 1, MI_NIF, "diseño", "Ana Test")


TICKET = {"emisor_nombre": "Bar Pepe", "emisor_nif": PROV, "numero": "T-88", "fecha": "10/09/2026",
          "base": "10,00", "iva": "1,00", "total": "11,00"}
TICKET_TXT = f"BAR PEPE\nNIF {PROV}\nFACTURA SIMPLIFICADA T-88\nBase 10,00 IVA 10% 1,00\nTOTAL 11,00"


class Pipeline(unittest.TestCase):
    def test_presupuesto_va_a_no_son_facturas(self):
        c = _db()
        d = {"emisor_nombre": "Estudio X", "emisor_nif": PROV, "receptor_nif": MI_NIF, "numero": "P-14", "fecha": "01/09/2026",
             "base": "100,00", "iva": "21,00", "total": "121,00"}
        self.assertEqual(_procesar(c, "p.png", d, f"PRESUPUESTO P-14\nEstudio X {PROV}\nCliente {MI_NIF}\nTotal 121,00"), "no_factura")
        self.assertEqual(c.execute("SELECT motivo FROM facturas").fetchone()[0], "no es una factura (título: presupuesto)")
        # a no-invoice never makes the real invoice with the same issuer, number and total a duplicate
        self.assertFalse(P.ya_registrada(c, 1, PROV, MI_NIF, "P-14", "2026-09-01", 121.0))

    def test_ticket_sin_regla_pregunta(self):
        c = _db()
        self.assertEqual(_procesar(c, "t.png", TICKET, TICKET_TXT), "revisar")
        self.assertIn("ticket sin tu NIF", c.execute("SELECT motivo FROM facturas").fetchone()[0])

    def test_regla_negocio_y_personal(self):
        c = _db()
        c.execute("INSERT INTO reglas_proveedor (cliente_id, emisor_nif, emisor_nombre, decision, ts) VALUES (1, ?, 'Bar Pepe', 'negocio', 0)", (PROV,))
        self.assertEqual(_procesar(c, "t1.png", TICKET, TICKET_TXT), "gasto")
        base, iva, total, mot, conf = c.execute("SELECT base, iva, total, motivo, confianza FROM facturas").fetchone()
        self.assertEqual((base, iva, total), (11.0, 0.0, 11.0))   # IVA sin factura a mi nombre: sumado al gasto
        self.assertIn("lo dijiste para Bar Pepe", mot); self.assertIn("IVA 1,00 € no deducible", mot)
        self.assertGreaterEqual(conf, 0.85)
        c.execute("UPDATE reglas_proveedor SET decision='personal'")
        self.assertEqual(_procesar(c, "t2.png", dict(TICKET, numero="T-89"), TICKET_TXT.replace("T-88", "T-89")), "descartar")

    def test_regla_no_toca_facturas_con_mi_nif(self):
        c = _db()
        c.execute("INSERT INTO reglas_proveedor (cliente_id, emisor_nif, emisor_nombre, decision, ts) VALUES (1, ?, 'Bar Pepe', 'personal', 0)", (PROV,))
        d = dict(TICKET, receptor_nif=MI_NIF, iva="2,10", base="10,00", total="12,10")
        txt = f"BAR PEPE {PROV}\nFactura nº T-90\nCliente {MI_NIF}\nBase 10,00 IVA 21% 2,10\nTotal 12,10"
        self.assertEqual(_procesar(c, "f.png", dict(d, numero="T-90"), txt), "gasto")
        self.assertEqual(c.execute("SELECT iva FROM facturas").fetchone()[0], 2.1)   # su IVA se deduce: intacto


PRESU = {"emisor_nombre": "Estudio X", "emisor_nif": PROV, "receptor_nif": MI_NIF, "numero": "P-14", "fecha": "01/09/2026",
         "base": "100,00", "iva": "21,00", "total": "121,00"}
PRESU_TXT = f"PRESUPUESTO P-14\nEstudio X {PROV}\nCliente {MI_NIF}\nTotal 121,00"
CARTA = {"emisor_nombre": "Gestoría Y", "emisor_nif": None, "receptor_nif": MI_NIF, "numero": None, "fecha": "02/09/2026",
         "base": None, "iva": None, "total": None}
CARTA_TXT = f"Estimada Ana ({MI_NIF}):\nLe recordamos que el plazo del modelo trimestral acaba el día 20.\nUn saludo"


class Voto(unittest.TestCase):
    """AI vote on what the document is (doc_type / doc_conf in the same reading), combined with the 'No son facturas' rules."""
    def _procesar(self, modo, nombre, d, text, **voto):
        c = _db(); P.VOTOS = []
        try:
            with mock.patch.dict(os.environ, {"VOTO_IA_NO_FACTURA": modo}):
                tipo = _procesar(c, nombre, dict(d, **voto), text)
            fila = c.execute("SELECT tipo, motivo FROM facturas").fetchone()
            return tipo, fila[1] if fila else None, (P.VOTOS or [None])[-1]
        finally:
            P.VOTOS = None

    def test_voto_ia_parseo(self):
        from core.motor import voto_ia
        self.assertEqual(voto_ia({"doc_type": "presupuesto", "doc_conf": 0.95}), ("presupuesto", 0.95))
        self.assertEqual(voto_ia({"doc_type": "Albarán", "doc_conf": "90%"}), ("albaran", 0.9))
        self.assertEqual(voto_ia({"doc_type": "factura simplificada", "doc_conf": 85}), ("factura_simplificada", 0.85))
        self.assertEqual(voto_ia({"doc_type": "nómina", "doc_conf": "0,92"}), ("nomina", 0.92))
        self.assertEqual(voto_ia({"doc_type": "Boletín", "doc_conf": 1}), ("otro", 1.0))   # qwen: fuera de la lista
        self.assertEqual(voto_ia({"doc_type": "factura rectificativa", "doc_conf": 1}), ("factura", 1.0))
        for malo in ({}, {"doc_type": "presupuesto"}, {"doc_conf": 0.99}, {"doc_type": "folleto raro", "doc_conf": 0.99},
                     {"doc_type": ["factura"], "doc_conf": 0.99}, {"doc_type": "factura", "doc_conf": "mucha"},
                     {"doc_type": "factura", "doc_conf": True}, {"doc_type": "factura", "doc_conf": -1},
                     {"doc_type": "factura", "doc_conf": 250}, {"doc_type": "factura", "doc_conf": float("nan")}):
            self.assertIsNone(voto_ia(malo), malo)

    def test_flag(self):
        import config
        for v, esp in (("", "off"), ("off", "off"), ("log", "log"), ("on", "on"), ("1", "on"), ("raro", "off")):
            with mock.patch.dict(os.environ, {"VOTO_IA_NO_FACTURA": v}): self.assertEqual(config.voto_ia_no_factura(), esp)
        from core import llm, motor
        with mock.patch.dict(os.environ, {"VOTO_IA_NO_FACTURA": ""}):   # apagado: el prompt y el schema de siempre
            self.assertEqual((motor._prompt(), motor._schema()), (motor.PROMPT, llm.FACTURA_SCHEMA))
        with mock.patch.dict(os.environ, {"VOTO_IA_NO_FACTURA": "log"}):
            self.assertIn("doc_type", motor._prompt()); self.assertIn("doc_type", motor._schema()["properties"])

    def test_de_acuerdo_archiva(self):
        tipo, mot, v = self._procesar("on", "p.png", PRESU, PRESU_TXT, doc_type="presupuesto", doc_conf=0.97)
        self.assertEqual((tipo, mot), ("no_factura", "no es una factura (título: presupuesto)"))
        self.assertEqual((v["reglas"], v["combinada"], v["cambia"]), ("archivar", "archivar", False))

    def test_ia_segura_de_factura_va_a_revisar(self):
        tipo, mot, v = self._procesar("on", "p.png", PRESU, PRESU_TXT, doc_type="factura", doc_conf=0.95)
        self.assertEqual(tipo, "revisar")
        self.assertTrue(mot.startswith("posible no-factura (título: presupuesto)")); self.assertIn("la IA la lee como factura", mot)
        self.assertEqual((v["reglas"], v["combinada"], v["cambia"]), ("archivar", "duda", True))
        # unsure AI: the rules win
        self.assertEqual(self._procesar("on", "p.png", PRESU, PRESU_TXT, doc_type="factura", doc_conf=0.6)[0], "no_factura")

    def test_log_no_cambia_nada(self):
        tipo, mot, v = self._procesar("log", "p.png", PRESU, PRESU_TXT, doc_type="factura", doc_conf=0.95)
        self.assertEqual((tipo, mot), ("no_factura", "no es una factura (título: presupuesto)"))
        self.assertEqual((v["modo"], v["voto"], v["combinada"], v["cambia"]), ("log", "factura", "duda", True))
        tipo, _, v = self._procesar("log", "c.png", CARTA, CARTA_TXT, doc_type="otro", doc_conf=0.97)
        self.assertEqual(tipo, "revisar"); self.assertEqual((v["combinada"], v["cambia"]), ("archivar", True))

    def test_solo_ia_sin_senales_archiva(self):
        tipo, mot, v = self._procesar("on", "c.png", CARTA, CARTA_TXT, doc_type="otro", doc_conf=0.97)
        self.assertEqual((tipo, mot), ("no_factura", "no es una factura (la IA lo lee como otro documento)"))
        self.assertEqual((v["reglas"], v["senales"]), ("nada", []))
        self.assertEqual(self._procesar("on", "c.png", CARTA, CARTA_TXT, doc_type="otro", doc_conf=0.7)[0], "revisar")   # unsure

    def test_solo_ia_con_senales_de_factura_no_archiva(self):
        txt = f"Estudio X {PROV}\nCliente {MI_NIF}\nBase 100,00 IVA 21,00 Total 121,00"
        d = dict(PRESU, numero=None)
        for caso, d_, t_ in (("número", dict(CARTA, numero="F-1"), CARTA_TXT),
                             ("NIF de emisor y receptor", d, txt),
                             ("base + IVA = total", dict(CARTA, base="100,00", iva="21,00", total="121,00"), CARTA_TXT),
                             ("dice factura", CARTA, CARTA_TXT + "\nAdjuntamos la factura de septiembre."),
                             ("foto sin texto", dict(CARTA, emisor_nif=PROV), "")):
            tipo, _, v = self._procesar("on", "c.png", d_, t_, doc_type="presupuesto", doc_conf=0.99)
            self.assertNotEqual(tipo, "no_factura", caso); self.assertTrue(v["senales"], caso); self.assertFalse(v["cambia"], caso)

    def test_casos_del_banco(self):   # tools/gen_no_facturas.py on Gemini: what VOTO_SEGURO and the signals were set from
        # Hacienda letter about the 'libros registro de facturas': the plural is not 'dice factura', the sure AI files it
        txt = (f"AGENCIA TRIBUTARIA\nREQUERIMIENTO DE DOCUMENTACIÓN\nObligado tributario: Ana Test   NIF: {MI_NIF}\n"
               "Deberá aportar los libros registro de facturas expedidas y recibidas.")
        self.assertEqual(self._procesar("on", "h.png", CARTA, txt, doc_type="otro", doc_conf=0.99)[0], "no_factura")
        # ticket whose number the model missed, one NIF, total only: the word alone keeps even a sure AI from filing it
        d = dict(TICKET, numero=None, base=None, iva=None)
        tipo, _, v = self._procesar("on", "t.png", d, f"BAR PEPE\nNIF {PROV}\nTICKET\nMenú del día\nTOTAL 11,00", doc_type="otro", doc_conf=0.99)
        self.assertNotEqual(tipo, "no_factura"); self.assertEqual(v["senales"], ["dice factura/ticket"])
        # the one real invoice the AI read as 'otro' (a workshop 'RECIBO', 0.85): below VOTO_SEGURO, and it has signals anyway
        txt = f"RECIBO\nTaller X   CIF {PROV}\nNº 2026-0564\nCliente: Ana Test  NIF {MI_NIF}\nTotal: 375,10 €"
        tipo, _, v = self._procesar("on", "r.png", dict(PRESU, numero=None), txt, doc_type="otro", doc_conf=0.85)
        self.assertNotEqual(tipo, "no_factura"); self.assertFalse(v["cambia"])

    def test_sin_voto_o_basura_no_cambia(self):
        for voto in ({}, {"doc_type": "zzz", "doc_conf": 0.99}, {"doc_type": "factura", "doc_conf": None},
                     {"doc_type": 7, "doc_conf": "x"}):
            tipo, _, v = self._procesar("on", "p.png", PRESU, PRESU_TXT, **voto)
            self.assertEqual(tipo, "no_factura", voto); self.assertIsNone(v["voto"], voto); self.assertFalse(v["cambia"], voto)
            self.assertEqual(self._procesar("on", "c.png", CARTA, CARTA_TXT, **voto)[0], "revisar", voto)

    def test_apagado_ni_vota(self):
        tipo, _, v = self._procesar("off", "p.png", PRESU, PRESU_TXT, doc_type="factura", doc_conf=0.99)
        self.assertEqual(tipo, "no_factura"); self.assertIsNone(v)


class Botones(unittest.TestCase):
    """core.datos answers: 'Sí es una factura', 'No es una factura', ticket Sí / No with 'Recordar', 'Olvidar'."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.path = os.path.join(self.tmp, "t.db")
        _db(self.path).close()
        self._env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path}); self._env.start()
        import core.datos as U; self.U = U

    def tearDown(self):
        self._env.stop()
        import shutil; shutil.rmtree(self.tmp, ignore_errors=True)

    def _fila(self, **kw):
        v = dict(hash="h", cliente_id=1, archivo="x.pdf", origen="upload", tipo="revisar", emisor_nombre="Bar Pepe", emisor_nif=PROV,
                 receptor_nif="", base=10.0, iva=1.0, irpf=0.0, total=11.0, cuadra=1, revisada=0, confianza=0.9, motivo="", numero="T-1")
        v.update(kw)
        with sqlite3.connect(self.path) as c:
            return c.execute(f"INSERT INTO facturas ({','.join(v)}) VALUES ({','.join('?' * len(v))})", tuple(v.values())).lastrowid

    def _get(self, rid, cols="tipo, base, iva, revisada, motivo, confianza"):
        with sqlite3.connect(self.path) as c: return c.execute(f"SELECT {cols} FROM facturas WHERE rowid=?", (rid,)).fetchone()

    def test_si_es_factura_vuelve_a_revisar(self):
        rid = self._fila(tipo="no_factura", receptor_nif=MI_NIF, confianza=0.95, motivo="no es una factura (título: pedido)")
        self.U.es_factura(1, rid)
        tipo, _, _, rev, mot, conf = self._get(rid)
        self.assertEqual((tipo, rev), ("gasto", 0)); self.assertLessEqual(conf, 0.5); self.assertIn("marcada como factura", mot)
        self.U.no_es_factura(1, rid)
        self.assertEqual(self._get(rid)[0], "no_factura")

    def test_ticket_si_recordar_y_olvidar(self):
        rid = self._fila(motivo="ticket sin tu NIF: revisa si es gasto del negocio")
        self.U.ticket_negocio(1, rid, True, recordar=True)
        self.assertEqual(self._get(rid)[:4], ("gasto", 11.0, 0.0, 1))   # cuadraba: aprobado con el IVA en el gasto
        self.assertEqual(self.U.supplier_rules(1), [{"emisor_nif": PROV, "emisor_nombre": "Bar Pepe", "decision": "negocio"}])
        self.U.forget_rule(1, PROV)
        self.assertEqual(self.U.supplier_rules(1), [])

    def test_ticket_si_sin_cuadrar_sigue_pendiente(self):
        rid = self._fila(cuadra=0, total=15.0)
        self.U.ticket_negocio(1, rid, True)
        tipo, base, iva, rev, mot, _ = self._get(rid)
        self.assertEqual((tipo, base, iva, rev), ("gasto", 15.0, 0.0, 0)); self.assertIn("comprueba el total", mot)
        self.assertEqual(self.U.supplier_rules(1), [])   # sin «Recordar», nada guardado

    def test_ticket_no(self):
        rid = self._fila()
        self.U.ticket_negocio(1, rid, False, recordar=True)
        self.assertEqual(self._get(rid)[0], "descartar")
        self.assertEqual(self.U.supplier_rules(1)[0]["decision"], "personal")


if __name__ == "__main__":
    unittest.main()
