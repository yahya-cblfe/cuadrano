"""El escaneo manual no frena la API: conexión propia fuera del pool, tiempo máximo, reintentos acotados, y un trabajo
colgado ('running') no bloquea un escaneo nuevo. BD temporal, sin Google ni IA reales."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""; _os_env.environ.setdefault("SCAN_PARALELO", "1")
import os, sys, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base


class EscaneoBase(Base):
    def setUp(self):
        super().setUp()
        self.e2 = mock.patch.dict(os.environ, {"GOOGLE_SYNC_ENABLED": "on", "GOOGLE_SCAN": "on"}); self.e2.start()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        cols = [r[1] for r in self.sql("PRAGMA table_info(google_tokens)")]
        self.sql(f"INSERT INTO google_tokens (cliente_id, {cols[1]}) VALUES (?, 'x')", (self.cid,))
        from api import fuentes
        self.F = fuentes; fuentes._JOBS.clear()

    def tearDown(self):
        self.F._JOBS.clear(); self.e2.stop(); super().tearDown()

    def esperar(self, jid, seg=5):
        for _ in range(int(seg / 0.05)):
            st = self.c.get(f"/v1/jobs/{jid}").json()
            if st["state"] not in ("running", "queued"): return st
            time.sleep(0.05)
        return st


class Escaneo(EscaneoBase):
    def test_conexion_propia_no_vuelve_al_pool(self):
        from core import db as D
        class Raw:
            closed = False
            def rollback(self): pass
            def close(self): self.closed = True
        D._POOL.clear()
        D.PgConn("u", raw=Raw(), pool=False).close(); self.assertEqual(D._POOL, [])
        D.PgConn("u", raw=Raw()).close(); self.assertEqual(len(D._POOL), 1); D._POOL.clear()

    def test_el_hilo_usa_conexion_propia_y_responde_al_instante(self):
        vistos = {}
        def lento(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            vistos.update(parar=parar, ceder=ceder); time.sleep(1.0); return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=lento), \
             mock.patch("core.pipeline.db", wraps=__import__("core.pipeline", fromlist=["db"]).db) as dbm:
            t = time.time(); r = self.c.post("/v1/sources/google/sync"); dt = time.time() - t
            self.assertEqual(r.status_code, 200); self.assertLess(dt, 0.8); self.assertIn("jobId", r.json())
            self.assertEqual(self.c.get(f"/v1/jobs/{r.json()['jobId']}").json()["state"], "running")
            time.sleep(0.2)
            self.assertIn(mock.call(propia=True), dbm.call_args_list)
            st = self.esperar(r.json()["jobId"]); self.assertEqual(st["state"], "done")
        self.assertTrue(callable(vistos["parar"])); self.assertGreater(vistos["ceder"], 0)

    def test_tiempo_maximo_corta_el_escaneo(self):
        def colgado(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            while not parar(): time.sleep(0.02)
            return {}
        with mock.patch.object(self.F, "MAX_ESCANEO_S", 0.3), mock.patch("core.pipeline.sincronizar", side_effect=colgado):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            st = self.esperar(jid, 5)
        self.assertEqual((st["state"], st["error"]), ("error", "timeout"))   # cortado por el tope: termina y la cuenta queda libre
        self.assertIn("processed", st); self.assertIn("total", st)

    def test_error_deja_el_estado_en_error(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=RuntimeError("boom")):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            self.assertEqual(self.esperar(jid)["state"], "error")

    def test_trabajo_colgado_no_bloquea_uno_nuevo(self):
        viejo = self.F._nuevo(self.cid); viejo.update(state="running", started=time.time() - self.F.MAX_ESCANEO_S - 120)
        self.F._JOBS["viejo"] = viejo
        with mock.patch("core.pipeline.sincronizar", side_effect=lambda *a, **k: {}):
            r = self.c.post("/v1/sources/google/sync")
            self.assertEqual(r.status_code, 200); self.assertNotEqual(r.json()["jobId"], "viejo")
        self.assertEqual((viejo["state"], viejo["error"]), ("error", "timeout"))

    def test_reintentos_y_tiempo_de_la_ia_acotados(self):
        from core import llm
        self.assertLessEqual(llm.REINTENTOS["attempts"], 3); self.assertLessEqual(llm.REINTENTOS["max_delay"], 10)
        self.assertLessEqual(llm.TIMEOUT_MS, 60_000)


class PipelineParar(EscaneoBase):
    def test_parar_corta_entre_documentos(self):
        import core.pipeline as P
        from core import storage
        con = P.db(); n = []
        for i in range(4): storage.guardar(f"sync/{self.cid}/d{i}.pdf", b"%PDF")
        with mock.patch.dict(os.environ, {"SIN_SYNC": "1"}), mock.patch.object(P, "procesar", side_effect=lambda *a, **k: n.append(1) or "ok"), \
             mock.patch.object(P, "memoria_alta", return_value=False):
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, parar=lambda: len(n) >= 2)
        con.close(); self.assertEqual(len(n), 2)


if __name__ == "__main__":
    unittest.main()
