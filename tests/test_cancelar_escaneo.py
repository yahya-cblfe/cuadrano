"""Cancelar el escaneo: POST /v1/scan/cancel -> {ok, state}; el hilo se para entre ficheros y lotes, conserva lo le\u00eddo
y el estado (job y GET /sources/google/scan) pasa a 'cancelled' con processed y total."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase


class Cancelar(EscaneoBase):
    def cancelar(self): return self.c.post("/v1/scan/cancel").json()
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def test_sin_escaneo_responde_idle(self):
        self.assertEqual(self.cancelar(), {"ok": True, "state": "idle"})

    def test_cancelar_a_mitad_con_escaneo_simulado(self):
        medio, paradas = threading.Event(), []
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            progreso(0, 10)
            for i in range(1, 4): progreso(i, 10)
            medio.set()
            while not parar(): time.sleep(0.02)   # trabaja hasta que lo cancelan
            paradas.append(1); return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(medio.wait(5))
            self.assertEqual(self.cancelar(), {"ok": True, "state": "cancelled"})
            for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):   # al momento, sin esperar al hilo
                self.assertEqual((st["state"], st["processed"], st["total"]), ("cancelled", 3, 10))
                self.assertIn("found", st); self.assertTrue(st["finished_at"])
            for _ in range(100):
                if paradas: break
                time.sleep(0.05)
            self.assertEqual(paradas, [1])   # el trabajo vio la bandera y acab\u00f3 limpio
            time.sleep(0.3)
            st = self.c.get(f"/v1/jobs/{jid}").json(); self.assertEqual((st["state"], st["processed"], st["total"]), ("cancelled", 3, 10))
            self.assertEqual(self.cancelar(), {"ok": True, "state": "idle"})   # ya no hay nada en curso
            self.F._JOBS.clear()   # tras recargar: sigue 'cancelled' (estado guardado)
            self.assertEqual(self.scan()["state"], "cancelled")

    def test_nuevo_escaneo_justo_despues_y_bandera_vieja_no_lo_para(self):
        vistas = []
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            vistas.append(parar()); progreso(1, 1); return {}
        espera = threading.Event()
        def colgado(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            espera.set()
            while not parar(): time.sleep(0.02)
            return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=colgado):
            self.c.post("/v1/sources/google/sync"); espera.wait(5); self.cancelar()
        with mock.patch("core.pipeline.sincronizar", side_effect=falso), mock.patch("core.ia_limites._plan", return_value="pro"):
            r = self.c.post("/v1/sources/google/sync"); self.assertEqual(r.status_code, 200)
            st = self.esperar(r.json()["jobId"])
        self.assertEqual((st["state"], st["processed"], st["total"]), ("done", 1, 1)); self.assertEqual(vistas, [False])

    def test_pipeline_real_conserva_lo_leido(self):
        import core.pipeline as P
        from core import storage
        for i in range(5): storage.guardar(f"sync/{self.cid}/d{i}.pdf", b"%PDF")
        n, tercero, seguir = [], threading.Event(), threading.Event()
        def procesar(*a, **k):
            n.append(1)
            if len(n) == 3: tercero.set(); seguir.wait(5)
            return "ingreso"
        with mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "procesar", side_effect=procesar), \
             mock.patch.object(P, "memoria_alta", return_value=False):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(tercero.wait(10))
            self.assertEqual(self.cancelar()["state"], "cancelled"); seguir.set(); time.sleep(1.0)
        st = self.c.get(f"/v1/jobs/{jid}").json()
        self.assertEqual((st["state"], st["total"]), ("cancelled", 5)); self.assertEqual(st["processed"], 3); self.assertEqual(len(n), 3)

    def test_las_descargas_paran_al_cancelar(self):
        from integrations import google_sync as G
        paginas = []
        def pedir(t): paginas.append(t); return {"files": [1], "nextPageToken": "mas"}
        self.assertEqual(len(G._paginas(pedir, "files", 100, parar=lambda: len(paginas) >= 2)), 2)   # no pide m\u00e1s lotes
        gets = []
        gm = mock.MagicMock()
        gm.users.return_value.messages.return_value.list.return_value.execute.return_value = {"messages": [{"id": f"{i}" * 8} for i in range(5)]}
        gm.users.return_value.messages.return_value.get.return_value.execute.side_effect = lambda **k: gets.append(1) or {"payload": {}}
        with mock.patch.object(G, "build", return_value=gm):
            G.sync_gmail(mock.MagicMock(), self.cid, "B12345674", parar=lambda: len(gets) >= 2)
        self.assertEqual(len(gets), 2)   # corta entre correos

class FoundEnVivo(EscaneoBase):
    """found = facturas nuevas guardadas por este escaneo, en vivo (no solo al terminar) y conservado al cancelar/parar."""
    def cancelar(self): return self.c.post("/v1/scan/cancel").json()
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def lanzar(self, bloquear_en=3, total=5, devuelve="ingreso"):
        import core.pipeline as P
        from core import storage
        for i in range(total): storage.guardar(f"sync/{self.cid}/d{i}.pdf", b"%PDF")
        self.n, self.llega, self.sigue = [], threading.Event(), threading.Event()
        def procesar(*a, **k):
            self.n.append(1)
            if len(self.n) == bloquear_en: self.llega.set(); self.sigue.wait(5)
            return devuelve
        self.parches = [mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "procesar", side_effect=procesar),
                        mock.patch.object(P, "memoria_alta", return_value=False)]
        for p in self.parches: p.start()
        self.addCleanup(lambda: [p.stop() for p in self.parches]); self.addCleanup(self.sigue.set)
        jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(self.llega.wait(10))
        return jid

    def test_found_sube_mientras_escanea(self):
        jid = self.lanzar()   # 2 filas guardadas y la 3.a en curso
        for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):
            self.assertEqual((st["state"], st["found"]), ("running", 2))
        from core import escaneo
        from core.pipeline import db
        c = db()
        try: self.assertEqual(escaneo.leer(c, self.cid)["found"], 2)   # tambien guardado en la BD (otra instancia, recarga)
        finally: c.close()
        self.sigue.set(); st = self.esperar(jid); self.assertEqual((st["state"], st["found"]), ("done", 5))

    def test_cancelado_conserva_lo_guardado_antes_de_parar(self):
        jid = self.lanzar()
        self.assertEqual(self.cancelar()["state"], "cancelled")
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["found"], 2)   # al momento: lo guardado hasta ahí
        self.sigue.set(); time.sleep(1.0)
        for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):
            self.assertEqual((st["state"], st["found"], st["processed"]), ("cancelled", 3, 3))   # y el fichero en curso, también
        self.F._JOBS.clear()   # tras recargar, de la BD
        st = self.scan(); self.assertEqual((st["state"], st["found"]), ("cancelled", 3))
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["found"], 3)

    def test_cancelado_en_otra_instancia_conserva_found(self):
        jid = self.lanzar()
        from core import escaneo
        from core.pipeline import db
        c = db()
        try: self.assertTrue(escaneo.cancelar_fila(c, self.cid))   # cancela en la BD, como otra instancia
        finally: c.close()
        time.sleep(3.4)   # el hilo mira la BD como mucho cada 3 s
        self.sigue.set(); time.sleep(1.0)
        st = self.c.get(f"/v1/jobs/{jid}").json()
        self.assertEqual(st["state"], "cancelled"); self.assertGreaterEqual(st["found"], 2)   # el hilo vio la marca y conservó lo guardado
        self.F._JOBS.clear(); st = self.scan(); self.assertEqual((st["state"], st["found"] >= 2), ("cancelled", True))

    def test_parado_sin_progreso_conserva_found(self):
        jid = self.lanzar()
        from core.pipeline import db
        c = db()
        try: c.execute("UPDATE escaneos_estado SET actualizado=? WHERE cliente_id=?", (time.time() - 5000, int(self.cid))); c.commit()
        finally: c.close()
        self.F._JOBS.clear()   # otra instancia, sin el hilo: solo la fila
        st = self.scan(); self.assertEqual(st["state"], "error"); self.assertEqual(st["found"], 2)   # parado/caducado: lo guardado se ve
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["found"], 2)


if __name__ == "__main__":
    unittest.main()
