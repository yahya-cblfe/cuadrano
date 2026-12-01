"""Progreso del escaneo durante el listado y la descarga: phase ('listing'|'downloading'|'processing'|null) y files_found
(ficheros encontrados en vivo; `found` sigue siendo el n\u00famero de facturas nuevas guardadas). Todo con mocks: sin Google ni IA."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, threading, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

FILES = [{"id": str(i), "name": f"f{i}.pdf", "mimeType": "application/pdf", "size": "10", "modifiedTime": f"2026-09-0{i}T10:00:00.000Z"}
         for i in (1, 2, 3)]


class Fases(EscaneoBase):
    def test_drive_informa_listado_y_descarga(self):
        from integrations import google_sync as G
        drive = mock.MagicMock(); ev = []
        drive.files.return_value.list.side_effect = lambda **kw: SimpleNamespace(execute=lambda: {"files": list(FILES)})
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")):
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674", avance=lambda *a: ev.append(a))
        self.assertEqual(len(nuevos), 3)
        self.assertEqual(ev[0], ("listing", 0, None, 3))             # listando: total aun desconocido, ficheros en vivo
        self.assertEqual(ev[1], ("downloading", 0, 3, 3))            # lista completa: total de Drive ya conocido
        self.assertEqual([e[1] for e in ev[1:]], [0, 0, 1, 2, 3])    # hechos por fichero, hasta el final
        self.assertEqual(ev[-1], ("downloading", 3, 3, 3))

    def test_drive_cancelado_entre_ficheros_no_marca_final(self):
        from integrations import google_sync as G
        drive = mock.MagicMock(); ev = []
        drive.files.return_value.list.side_effect = lambda **kw: SimpleNamespace(execute=lambda: {"files": list(FILES)})
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")):
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674", parar=lambda: len(ev) >= 4, avance=lambda *a: ev.append(a))
        self.assertLess(len(nuevos), 3); self.assertNotEqual(ev[-1], ("downloading", 3, 3, 3))

    def _gmail(self, **kw):
        from integrations import google_sync as G
        gmail = mock.MagicMock()
        gmail.users.return_value.messages.return_value.list.return_value.execute.side_effect = [
            {"messages": [{"id": "m1aaaaaa"}, {"id": "m2bbbbbb"}]}, {"messages": [{"id": "m3cccccc"}]}]
        gmail.users.return_value.messages.return_value.get.return_value.execute.return_value = {"payload": {"parts": []}}
        ev = []
        with mock.patch.object(G, "build", return_value=gmail):
            G.sync_gmail(mock.MagicMock(), self.cid, "B12345674", avance=lambda *a: ev.append(a), **kw)
        return ev

    def test_gmail_informa_por_consulta_y_por_correo(self):
        ev = self._gmail()
        self.assertEqual(ev[0], ("listing", 0, None, 2))             # primera consulta: total desconocido
        self.assertEqual(ev[1], ("downloading", 0, 2, 2))
        self.assertIn(("downloading", 1, 2, 2), ev); self.assertIn(("downloading", 2, 2, 2), ev)
        self.assertIn(("listing", 2, 2, 3), ev)                      # segunda consulta: total de lo ya listado
        self.assertEqual(ev[-1], ("downloading", 3, 3, 3))
        hechos = [e[1] for e in ev]; self.assertEqual(hechos, sorted(hechos))   # nunca retrocede
        self.assertEqual({e[0] for e in ev}, {"listing", "downloading"})

    def test_gmail_cancelado_entre_correos(self):
        gets = []
        from integrations import google_sync as G
        gmail = mock.MagicMock(); evs = []
        gmail.users.return_value.messages.return_value.list.return_value.execute.return_value = {"messages": [{"id": f"m{i}xxxxxx"} for i in range(5)]}
        def get(**k): gets.append(1); return SimpleNamespace(execute=lambda **kw: {"payload": {"parts": []}})
        gmail.users.return_value.messages.return_value.get.side_effect = get
        with mock.patch.object(G, "build", return_value=gmail):
            G.sync_gmail(mock.MagicMock(), self.cid, "B12345674", parar=lambda: len(gets) >= 2, avance=lambda *a: evs.append(a))
        self.assertEqual(len(gets), 2); self.assertNotIn(("downloading", 5, 5, 5), evs)

    def test_pipeline_secuencia_de_fases_y_ficheros_en_vivo(self):
        import core.pipeline as P
        from core import storage
        for n in ("d1.pdf", "d2.pdf", "d3.pdf", "gmail_x_a.pdf", "gmail_x_b.pdf"): storage.guardar(f"sync/{self.cid}/{n}", b"%PDF")
        def drive(creds, cid, nif, parar=None, avance=None, alnuevo=None, **k):
            avance("listing", 0, None, 1); avance("listing", 0, None, 3)
            avance("downloading", 0, 3, 3)
            for i in range(3): avance("downloading", i, 3, 3)
            avance("downloading", 3, 3, 3); return ["d1.pdf", "d2.pdf", "d3.pdf"]
        def gmail(creds, cid, nif, desde=None, parar=None, avance=None, alnuevo=None, **k):
            avance("listing", 0, None, 2); avance("downloading", 0, 2, 2); avance("downloading", 1, 2, 2); avance("downloading", 2, 2, 2)
            return ["gmail_x_a.pdf", "gmail_x_b.pdf"]
        ev, prog = [], []
        class Prog:
            def __call__(self, h, t): prog.append((h, t))
            def evento(self, fase, h, t, a): ev.append((fase, h, t, a))
        con = P.db()
        with mock.patch.object(P, "procesar", return_value="ingreso"), mock.patch.object(P, "memoria_alta", return_value=False), \
             mock.patch.object(P.config, "sin_sync", return_value=False), mock.patch("core.google_oauth.toca_escanear", return_value=True), \
             mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])), \
             mock.patch.object(P, "sync_drive", side_effect=drive), mock.patch.object(P, "sync_gmail", side_effect=gmail):
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, progreso=Prog())
        con.close()
        fases = [e[0] for e in ev]
        self.assertEqual(fases[0], "listing"); self.assertEqual(fases[-1], "processing")
        self.assertEqual(list(dict.fromkeys(fases)), ["listing", "downloading", "processing"])   # orden de fases, sin volver atras
        self.assertTrue(all(e[2] is None for e in ev if e[0] == "listing"))   # mientras lista, total desconocido
        self.assertEqual(next(e for e in ev if e[0] == "downloading"), ("downloading", 0, 3, 3))   # Drive listado: total ya conocido, ficheros 3
        gm = [e for e in ev if e[0] == "downloading" and e[2] == 5]   # Gmail suma sobre Drive: total 3+2
        self.assertTrue(gm); self.assertEqual(gm[-1], ("downloading", 5, 5, 5))
        dl = [e for e in ev if e[0] != "processing"]
        self.assertEqual([e[1] for e in dl], sorted(e[1] for e in dl))   # hechos de la descarga no retroceden
        self.assertEqual([e[3] for e in ev], sorted(e[3] for e in ev))   # ficheros encontrados: solo crece
        self.assertEqual(ev[-1], ("processing", 0, 5, 5)); self.assertEqual(prog[0], (0, 5)); self.assertEqual(prog[-1], (5, 5))

    def test_progreso_sin_evento_sigue_funcionando(self):
        import core.pipeline as P
        con = P.db(); visto = []
        with mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "memoria_alta", return_value=False):
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, progreso=lambda h, t: visto.append((h, t)))
        con.close(); self.assertEqual(visto, [(0, 0)])   # una funcion normal (sin .evento) recibe lo de siempre


class Api(EscaneoBase):
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def test_idle_lleva_phase_nula_y_files_found_cero(self):
        r = self.scan(); self.assertEqual((r["state"], r["phase"], r["files_found"]), ("idle", None, 0))

    def test_phase_y_files_found_en_vivo_persistidos_y_found_intacto(self):
        listando, bajando, sigue = threading.Event(), threading.Event(), threading.Event()
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            progreso.evento("listing", 0, None, 120); listando.set()
            bajando.wait(5)
            progreso.evento("downloading", 3, 10, 10); self.paso.set(); sigue.wait(5)
            progreso.evento("processing", 0, 12, 12); progreso(12, 12); return {}
        self.paso = threading.Event()
        with mock.patch("core.pipeline.sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(listando.wait(5))
            for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):
                self.assertEqual((st["state"], st["phase"], st["total"], st["files_found"], st["found"]), ("running", "listing", None, 120, 0))
            bajando.set(); self.assertTrue(self.paso.wait(5))
            for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):
                self.assertEqual((st["phase"], st["processed"], st["total"], st["files_found"]), ("downloading", 3, 10, 120))   # files_found no baja
            from core import escaneo
            con = __import__("core.pipeline", fromlist=["db"]).db(); fila = escaneo.leer(con, self.cid); con.close()
            self.assertEqual((fila["phase"], fila["files_found"]), ("downloading", 120))   # estado guardado al cambiar de fase
            sigue.set(); fin = self.esperar(jid)
        self.assertEqual((fin["state"], fin["phase"], fin["files_found"], fin["processed"], fin["total"]), ("done", None, 120, 12, 12))
        self.F._JOBS.clear()   # recarga / otra instancia: sale del estado guardado
        st = self.scan(); self.assertEqual((st["state"], st["phase"], st["files_found"]), ("done", None, 120))
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["phase"], None)

    def test_cancelar_en_cada_fase_deja_phase_nula(self):
        for fase in ("listing", "downloading", "processing"):
            hecho, sigue = threading.Event(), threading.Event(); self.F._JOBS.clear()
            def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, fase=fase):
                progreso.evento(fase, 0, None if fase == "listing" else 4, 4); hecho.set()
                for _ in range(100):
                    if parar(): break      # el escaneo mira la bandera en cada fase
                    sigue.wait(0.05)
                return {}
            with mock.patch("core.pipeline.sincronizar", side_effect=falso):
                jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(hecho.wait(5))
                self.assertEqual(self.scan()["phase"], fase)
                r = self.c.post("/v1/scan/cancel").json(); self.assertEqual(r["state"], "cancelled")
                st = self.c.get(f"/v1/jobs/{jid}").json(); self.assertEqual((st["state"], st["phase"]), ("cancelled", None))
                self.esperar(jid)

    def test_error_deja_phase_nula(self):
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            progreso.evento("downloading", 1, 3, 3); raise RuntimeError("boom")
        with mock.patch("core.pipeline.sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; st = self.esperar(jid)
        self.assertEqual((st["state"], st["phase"], st["files_found"]), ("error", None, 3))


if __name__ == "__main__":
    unittest.main()
