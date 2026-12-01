"""Estado del escaneo: GET /v1/jobs/{id} y GET /v1/sources/google/scan (state queued|running|done|error|idle, processed, total,
started_at, finished_at, found, error), progreso desde el pipeline, tope duro, trabajos colgados y estado guardado en BD."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, re, sys, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

ISO = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
CLAVES = {"state", "processed", "total", "started_at", "finished_at", "found"}


class Estado(EscaneoBase):
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def test_idle_si_nunca_escaneo(self):
        r = self.scan()
        self.assertEqual((r["state"], r["processed"], r["found"]), ("idle", 0, 0))
        self.assertTrue(CLAVES <= set(r)); self.assertIsNone(r["started_at"])

    def test_progreso_en_vivo_y_final(self):
        sigue, medio = threading.Event(), threading.Event()
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            progreso(0, 4); progreso(2, 4); medio.set(); sigue.wait(5); progreso(4, 4); return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            self.assertTrue(medio.wait(5))
            for st in (self.c.get(f"/v1/jobs/{jid}").json(), self.scan()):
                self.assertEqual((st["state"], st["processed"], st["total"]), ("running", 2, 4))
                self.assertRegex(st["started_at"], ISO); self.assertIsNone(st["finished_at"]); self.assertIn("found", st)
            self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["jobId"], jid)
            sigue.set(); fin = self.esperar(jid)
        for st in (fin, self.scan()):
            self.assertEqual((st["state"], st["processed"], st["total"]), ("done", 4, 4))
            self.assertRegex(st["finished_at"], ISO); self.assertNotIn("error", st)

    def test_total_nulo_mientras_se_lista_y_final_con_numeros(self):
        sigue, listando = threading.Event(), threading.Event()
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            listando.set(); sigue.wait(5); return {}   # nunca llega a conocer el total
        with mock.patch("core.pipeline.sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; listando.wait(5)
            st = self.c.get(f"/v1/jobs/{jid}").json(); self.assertIsNone(st["total"]); self.assertEqual(st["processed"], 0)
            sigue.set(); fin = self.esperar(jid)
        self.assertEqual((fin["state"], fin["processed"], fin["total"]), ("done", 0, 0))   # estados finales: siempre numeros

    def test_error_lleva_processed_total_y_error(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=RuntimeError("boom")):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; st = self.esperar(jid)
        self.assertEqual((st["state"], st["error"], st["processed"], st["total"]), ("error", "RuntimeError", 0, 0))
        self.assertEqual(self.scan()["state"], "error")

    def test_hilo_muerto_no_bloquea(self):
        t = threading.Thread(target=lambda: None); t.start(); t.join()
        j = self.F._nuevo(self.cid); j.update(state="running", hilo=t); self.F._JOBS["muerto"] = j
        self.assertEqual(self.scan()["state"], "error"); self.assertEqual(j["error"], "interrupted")
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}):
            r = self.c.post("/v1/sources/google/sync"); self.assertNotEqual(r.json()["jobId"], "muerto")
            self.assertEqual(self.esperar(r.json()["jobId"])["state"], "done")

    def test_sin_progreso_se_da_por_colgado(self):
        j = self.F._nuevo(self.cid); j.update(state="running", ts=time.time() - self.F.SIN_PROGRESO_S - 5); self.F._JOBS["parado"] = j
        st = self.c.get("/v1/jobs/parado").json()
        self.assertEqual((st["state"], st["error"]), ("error", "stalled")); self.assertIsNotNone(st["total"])

    def test_estado_guardado_sobrevive_a_recargar(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; antes = self.esperar(jid)
        self.F._JOBS.clear()   # otra instancia / reinicio
        st = self.scan()
        self.assertEqual((st["state"], st["processed"], st["total"], st["jobId"]), ("done", 0, 0, jid))
        self.assertTrue(CLAVES <= set(st)); self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["state"], "done")
        self.assertEqual(self.c.get("/v1/jobs/otro").status_code, 404)

    def test_fila_vieja_running_no_bloquea_y_se_ve_como_error(self):
        from core import escaneo
        con = __import__("core.pipeline", fromlist=["db"]).db()
        j = self.F._nuevo(self.cid); j.update(state="running")
        escaneo.guardar(con, self.cid, "fantasma", j)
        con.execute("UPDATE escaneos_estado SET actualizado=? WHERE cliente_id=?", (time.time() - 3600, self.cid)); con.commit(); con.close()
        self.assertEqual((self.scan()["state"], self.scan()["error"]), ("error", "stalled"))
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}):
            r = self.c.post("/v1/sources/google/sync"); self.assertNotEqual(r.json()["jobId"], "fantasma")
            self.esperar(r.json()["jobId"])

    def test_fila_reciente_de_otra_instancia_bloquea(self):
        from core import escaneo
        con = __import__("core.pipeline", fromlist=["db"]).db()
        j = self.F._nuevo(self.cid); j.update(state="running"); escaneo.guardar(con, self.cid, "ajeno", j); con.close()
        with mock.patch("core.pipeline.sincronizar", side_effect=AssertionError("no debe lanzarse")):
            self.assertEqual(self.c.post("/v1/sources/google/sync").json(), {"jobId": "ajeno"})
        self.assertEqual(self.c.get("/v1/jobs/ajeno").json()["state"], "running")

    def test_cada_cuenta_ve_solo_lo_suyo(self):
        from core import escaneo
        con = __import__("core.pipeline", fromlist=["db"]).db()
        j = self.F._nuevo(99999); j.update(state="done", found=7); escaneo.guardar(con, 99999, "otra", j); con.close()
        self.assertEqual(self.scan()["state"], "idle"); self.assertEqual(self.c.get("/v1/jobs/otra").status_code, 404)


class Progreso(EscaneoBase):
    def test_sincronizar_informa_processed_total(self):
        import core.pipeline as P
        from core import storage
        con = P.db(); visto = []
        for i in range(3): storage.guardar(f"sync/{self.cid}/d{i}.pdf", b"%PDF")
        with mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "procesar", return_value="ingreso"), \
             mock.patch.object(P, "memoria_alta", return_value=False):
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, progreso=lambda h, t: visto.append((h, t)))
        con.close()
        self.assertEqual(visto, [(0, 3), (1, 3), (2, 3), (3, 3)])

    def test_resultado_es_json(self):
        """La pasada de /sync devuelve el resultado en JSON: los contadores van como dict, no como objeto Contadores."""
        import json
        import core.pipeline as P
        from core import storage
        con = P.db()
        storage.guardar(f"sync/{self.cid}/j0.pdf", b"%PDF")
        with mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "procesar", return_value="ingreso"), \
             mock.patch.object(P, "memoria_alta", return_value=False):
            res = P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None)
        con.close()
        r = res[self.cid]
        self.assertIsInstance(r["contadores"], dict); self.assertEqual(r["contadores"]["facturas"], 1)
        json.dumps({str(k): v for k, v in res.items()})   # sin TypeError


if __name__ == "__main__":
    unittest.main()
