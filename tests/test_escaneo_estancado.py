"""Escaneo que no termina: la fila persistida 'running' se limpia al leer por antiguedad (tope duro 20 min, error 'timeout')
o por no escribir progreso (10 min, error 'stalled'); el hilo anota su ultimo progreso en cada llamada (listado, descarga y
proceso). Sin red ni Google; BD temporal."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase


class Estancado(EscaneoBase):
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def fila(self, empezado_hace, actualizado_hace, jid="viejo"):
        from core import escaneo
        from core.db import connect
        c = connect(self.path)
        try:
            ahora = time.time()
            escaneo.guardar(c, self.cid, jid, {"state": "running", "processed": 1, "total": 9, "found": 0, "phase": "downloading",
                                               "files_found": 9, "started": ahora - empezado_hace})
            c.execute("UPDATE escaneos_estado SET actualizado=? WHERE cliente_id=?", (ahora - actualizado_hace, self.cid)); c.commit()
        finally: c.close()

    def test_tope_duro_aunque_siga_escribiendo(self):
        E = __import__("core.escaneo", fromlist=["x"])
        self.fila(empezado_hace=E.TOPE_DURO_S + 60, actualizado_hace=3)
        st = self.scan()
        self.assertEqual((st["state"], st.get("error"), st["phase"]), ("error", "timeout", None))
        self.assertIsNotNone(st["finished_at"])
        j = self.c.get("/v1/jobs/viejo").json()
        self.assertEqual((j["state"], j.get("error")), ("error", "timeout"))

    def test_sin_progreso_es_stalled(self):
        self.fila(empezado_hace=800, actualizado_hace=self.F.SIN_PROGRESO_S + 60)
        st = self.scan()
        self.assertEqual((st["state"], st.get("error"), st["phase"]), ("error", "stalled", None))

    def test_con_progreso_reciente_y_dentro_del_tope_sigue_running(self):
        E = __import__("core.escaneo", fromlist=["x"])
        self.fila(empezado_hace=E.TOPE_DURO_S - 100, actualizado_hace=5)   # mas de 15 min pero escribiendo: sigue
        st = self.scan()
        self.assertEqual((st["state"], st["phase"]), ("running", "downloading"))

    def test_fila_estancada_no_bloquea_un_escaneo_nuevo(self):
        E = __import__("core.escaneo", fromlist=["x"])
        self.fila(empezado_hace=E.TOPE_DURO_S + 60, actualizado_hace=3)
        def hecho(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, **k): progreso(1, 1); return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=hecho):
            r = self.c.post("/v1/sources/google/sync")
            self.assertEqual(r.status_code, 200)
            jid = r.json()["jobId"]; self.assertNotEqual(jid, "viejo")
            self.assertEqual(self.esperar(jid)["state"], "done")

    def test_en_memoria_sin_progreso_es_stalled(self):
        j = self.F._nuevo(self.cid); j.update(state="running", ts=time.time() - self.F.SIN_PROGRESO_S - 30)
        self.F._JOBS["mem"] = j
        st = self.scan()
        self.assertEqual((st["state"], st.get("error")), ("error", "stalled"))

    def test_el_hilo_anota_ultimo_progreso_en_cada_llamada(self):
        from core import escaneo
        from core.db import connect
        marcas, filas = [], []
        def esc(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, **k):
            j = next(iter(self.F._JOBS.values()))
            for llamar in (lambda: progreso.evento("listing", 0, None, 3), lambda: progreso.evento("downloading", 0, 3, 3),
                           lambda: progreso.evento("downloading", 1, 3, 3), lambda: progreso.evento("processing", 0, 2, 3),
                           lambda: progreso(1, 2)):
                j["ts"] = 0; llamar(); marcas.append(j["ts"] > 0)
            c2 = connect(self.path)
            try: filas.append(escaneo.leer(c2, self.cid))   # la fase cambio: se escribio en BD con su 'actualizado'
            finally: c2.close()
            return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=esc):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.esperar(jid)
        self.assertEqual(marcas, [True] * 5)
        self.assertTrue(filas and time.time() - filas[0]["actualizado"] < 30 and filas[0]["state"] == "running")


if __name__ == "__main__":
    unittest.main()
