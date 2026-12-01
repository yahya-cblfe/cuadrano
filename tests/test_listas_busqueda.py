"""Listas rápidas y búsqueda (API v1): filtros, orden y paginación en SQL con el mismo estado que antes; búsqueda por texto
del documento, nombre, número y NIF normalizado (y solo en la propia cuenta); periodos y recuentos sin descargar listas;
No detectadas sin preguntar al almacenamiento por fila; detalle con NIF y texto; mover a No detectadas; el texto se borra
con la factura. BD y almacenamiento temporales."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, random, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base as _ApiBase


class Listas(_ApiBase):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]

    def test_estado_sql_igual_que_el_de_siempre(self):
        from api.facturas import estado
        from core import consultas
        from core.pipeline import db
        from core.datos import load_client
        random.seed(3)
        for i in range(120):
            self.factura(self.cid, tipo=random.choice(["gasto", "ingreso", "revisar", "no_factura", "descartar", "duplicada"]),
                         cuadra=random.choice([0, 1, None]), revisada=random.choice([0, 1]), confianza=random.choice([None, 0.5, 0.9, 50, 95]),
                         fecha=f"2026-{random.randint(1, 12):02d}-10")
        t = load_client(self.cid)[1]
        antes = {int(r.rid): estado(r) for _, r in t.iterrows()}
        c = db()
        try:
            for st in ("confirmada", "por_revisar", "descartada"):
                page, total = consultas.pagina(c, self.cid, status=st, limit=500)
                self.assertEqual(sorted(int(x) for x in page.rid), sorted(k for k, v in antes.items() if v == st), st)
        finally: c.close()

    def test_paginas_orden_y_filtros(self):
        for i, (f, tot) in enumerate([("2026-01-05", 50), ("2026-04-02", 300), ("2025-11-20", 10), ("2026-04-28", 120)]):
            self.factura(self.cid, fecha=f, anio=int(f[:4]), trimestre=(int(f[5:7]) - 1) // 3 + 1, total=float(tot), base=tot / 1.21, iva=tot - tot / 1.21)
        r = self.c.get("/v1/invoices?limit=2").json()
        self.assertEqual((len(r["items"]), r["total"], r["next"]), (2, 4, "2"))
        self.assertEqual([x["date"] for x in r["items"]], ["2026-04-28", "2026-04-02"])
        self.assertEqual([x["total"] for x in self.c.get("/v1/invoices?sort=amount_desc").json()["items"]], [300.0, 120.0, 50.0, 10.0])
        self.assertEqual(self.c.get("/v1/invoices?year=2026&quarter=2").json()["total"], 2)
        self.assertEqual(self.c.get("/v1/invoices?sort=xx").status_code, 400)
        self.assertEqual(self.c.get("/v1/invoices/periods").json(), [{"year": 2026, "q": 2, "n": 2}, {"year": 2026, "q": 1, "n": 1}, {"year": 2025, "q": 4, "n": 1}])

    def test_busqueda_nif_numero_y_texto_del_documento(self):
        from core import textos
        from core.pipeline import db
        self.factura(self.cid, emisor_nombre="Viveros Martín S.L.", emisor_nif="B12345674", numero="F-2026/0012")
        self.factura(self.cid, emisor_nombre="Viveroz Martn", emisor_nif="X", numero="")   # la IA leyó mal nombre, NIF y número
        rid = self.sql("SELECT rowid FROM facturas WHERE emisor_nombre='Viveroz Martn'")[0][0]
        c = db()
        try: textos.guardar(c, self.cid, rid, "FACTURA Nº A-778\nTransportes Ébano, S.L. · CIF B-89.931.653\nTotal 99,00 €", "pdf"); c.commit()
        finally: c.close()
        busca = lambda q: [x["issuer"] for x in self.c.get("/v1/invoices", params={"q": q}).json()["items"]]  # noqa: E731
        self.assertEqual(busca("B-12.345.674"), ["Viveros Martín S.L."])          # NIF con guiones y puntos
        self.assertEqual(busca("es b12345674"), ["Viveros Martín S.L."])          # con «ES» y minúsculas
        self.assertEqual(busca("2026/0012"), ["Viveros Martín S.L."])             # número
        self.assertEqual(busca("ebano"), ["Viveroz Martn"])                       # texto del papel, sin tilde
        self.assertEqual(busca("B89931653"), ["Viveroz Martn"])                   # NIF solo en el documento
        self.assertEqual(busca("A778"), ["Viveroz Martn"])
        otro = self.otro_cliente()
        self.assertEqual([x["issuer"] for x in otro.get("/v1/invoices", params={"q": "ebano"}).json()["items"]], [])   # otra cuenta: nada

    def otro_cliente(self):
        from starlette.testclient import TestClient
        c = TestClient(self.c.app, base_url="https://api.cuadrano.com")
        self.alta("bea@gmail.com", nif="87654321X", cliente=c)
        return c

    def test_borrar_quita_su_texto(self):
        from core import textos
        from core.pipeline import db
        self.factura(self.cid)
        rid = self.sql("SELECT rowid FROM facturas")[0][0]
        c = db()
        try: textos.guardar(c, self.cid, rid, "texto secreto de la factura", "pdf"); c.commit()
        finally: c.close()
        self.assertEqual(self.c.delete(f"/v1/invoices/{rid}").status_code, 200)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM factura_textos")[0][0], 0)

    def test_detalle_con_nif_y_texto_y_mover_a_no_detectadas(self):
        from core import storage, textos
        from core.pipeline import db
        self.factura(self.cid, archivo="upload_abcd1234_f.pdf", emisor_nif="B12345674", numero="F-9")
        rid = self.sql("SELECT rowid FROM facturas")[0][0]
        storage.guardar(f"sync/{self.cid}/upload_abcd1234_f.pdf", b"%PDF-1.4 x")
        c = db()
        try: textos.guardar(c, self.cid, rid, "FACTURA F-9", "pdf"); c.commit()
        finally: c.close()
        d = self.c.get(f"/v1/invoices/{rid}").json()
        self.assertEqual((d["number"], d["detail"]["issuerNif"], d["detail"]["text"], d["detail"]["fileName"]), ("F-9", "B12345674", "FACTURA F-9", "f.pdf"))
        self.assertIn("attachment", self.c.get(f"/v1/invoices/{rid}/file?download=1").headers["content-disposition"])
        m = self.c.post(f"/v1/invoices/{rid}/move-to-undetected").json()
        self.assertTrue(m["hasFile"])
        self.assertEqual(self.c.get(f"/v1/invoices/{rid}").status_code, 404)
        nd = self.c.get("/v1/undetected").json()
        self.assertEqual([(x["name"], x["source"], x["reason"]) for x in nd], [("f.pdf", "upload", "La quitaste de Facturas.")])

    def test_no_detectadas_paginas_y_recuento_sin_almacenamiento_por_fila(self):
        from core import no_detectadas as N, storage
        for i in range(7): N.registrar_descartado(self.cid, "gmail" if i % 2 else "drive", f"d{i}.pdf", "Sin NIF del titular.", "sin_nif_titular", data=b"x")
        with mock.patch.object(storage, "existe", side_effect=AssertionError("la lista no debe preguntar al almacenamiento")):
            p = self.c.get("/v1/undetected?limit=3").json()
            self.assertEqual((len(p["items"]), p["total"], p["next"]), (3, 7, "3"))
            self.assertEqual(p["bySource"], {"drive": 4, "gmail": 3})
            self.assertEqual(self.c.get("/v1/undetected/count").json(), {"total": 7, "bySource": {"drive": 4, "gmail": 3}})
            self.assertEqual(len(self.c.get("/v1/undetected").json()), 7)   # sin limit: la lista entera, como antes
        self.assertEqual(self.c.delete("/v1/undetected").json()["deleted"], 7)
        self.assertEqual(self.c.get("/v1/undetected/count").json()["total"], 0)


class Prefiltro(unittest.TestCase):
    YO = "12345678Z"

    def test_reglas(self):
        from core.prefiltro import decidir
        fact = lambda cliente: f"FACTURA F-1 Fecha 01/02/2026 Proveedor SL CIF B12345674 Cliente {cliente} Base 100,00 IVA 21% 21,00 TOTAL 121,00 €"  # noqa: E731
        self.assertIsNone(decidir(fact("NIF 12.345.678-Z"), self.YO))                                    # lleva el NIF del titular
        self.assertIsNone(decidir(fact("ES12345678Z"), self.YO))
        self.assertEqual(decidir(fact("Otra SL CIF B89931653"), self.YO)[0], "nif_distinto")             # emisor y receptor de otros
        self.assertEqual(decidir(fact("Ana (sin NIF)"), self.YO)[0], "sin_nif_titular")                 # solo el del emisor
        self.assertIsNone(decidir("FACTURA SIMPLIFICADA Bar Pepe B12345674 2 cafés TOTAL 3,20 € IVA incluido", self.YO))   # ticket: a la IA
        self.assertEqual(decidir("Newsletter de octubre: novedades, ofertas y eventos para darte de baja pulsa aquí", self.YO)[0], "no_parece_factura")
        self.assertIsNone(decidir("", self.YO)); self.assertIsNone(decidir("12", self.YO))               # escaneo sin texto: a la IA

    def test_subida_sin_nif_no_gasta_ia_y_dice_por_que(self):
        import tempfile
        from pathlib import Path
        from core.db import connect, init_db
        from core import pipeline as P
        from reportlab.pdfgen import canvas
        tmp = Path(tempfile.mkdtemp()); db = str(tmp / "p.db"); init_db(connect(db)).close()
        c = connect(db); c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana', ?)", (self.YO,)); c.commit(); c.close()
        f = tmp / "otra.pdf"; cv = canvas.Canvas(str(f))
        for j, l in enumerate(["FACTURA F-1", "Fecha 01/02/2026", "Proveedor SL CIF B12345674", "Cliente Otra SL CIF B89931653", "Base 100,00", "IVA 21% 21,00", "TOTAL 121,00"]):
            cv.drawString(60, 780 - 16 * j, l)
        cv.save()
        import config
        with mock.patch.dict(os.environ, {"FACTURAS_DB": db, "STORAGE": "local"}), mock.patch.object(config, "DATOS_DIR", tmp / "datos"), \
             mock.patch("core.llm.extraer", side_effect=AssertionError("no debe llegar a la IA")):
            r = P.ingest_file(1, f, origen="upload")
            from core import no_detectadas as N
            filas = N.listar(1)
        self.assertEqual((r["estado"], r["motivo"]), ("descartado", "NIF distinto al del titular"))
        self.assertEqual([(x["source"], x["reasonCode"]) for x in filas], [("upload", "nif_distinto")])


class ContadoresEscaneo(unittest.TestCase):
    def test_resultados(self):
        from core.pipeline import Contadores
        vistos = []
        k = Contadores(1, vistos.append)
        for t, cod, mot, ia in [("gasto", None, None, True), ("revisar", None, None, True), ("repetida", "repetida", "Ya estaba", False),
                                ("duplicada", "duplicada", "Dup", True), ("no es tuya", "sin_nif_titular", "Sin NIF del titular.", False),
                                ("no es tuya", "sin_nif_titular", "Sin NIF del titular.", True), ("antigua", "antigua", "Es anterior", True)]:
            k.resultado(t, cod, mot, ia)
        k.descarga("ya_procesada"); k.descarga("no_detectada", "plantilla", "Es una plantilla sin rellenar."); k.sumar("errores"); k.cerrar()
        d = k.copia()
        self.assertEqual({x: d[x] for x in ("escaneados", "facturas", "no_detectadas", "duplicadas", "ya_procesadas", "errores")},
                         {"escaneados": 10, "facturas": 2, "no_detectadas": 4, "duplicadas": 1, "ya_procesadas": 2, "errores": 1})
        self.assertEqual(d["motivos"]["sin_nif_titular"], {"motivo": "Sin NIF del titular", "n": 2, "con_ia": 1})
        self.assertEqual(d["motivos"]["plantilla"]["con_ia"], 0)
        self.assertTrue(vistos)   # se avisó en vivo


if __name__ == "__main__":
    unittest.main()
