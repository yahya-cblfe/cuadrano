"""Estado del escaneo: cancelar un escaneo en curso lo pasa a 'cancelled' y uno ya terminado no cambia; el estado sobrevive a
un proceso nuevo (se lee de escaneos_estado); un escaneo de más de MAX_ESCANEO_S (900 s) no se queda 'running'; y la cola se
lee de lo más reciente a lo más antiguo. Sin red ni Google: sincronizar simulado. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase


def hecho(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, **k):
    progreso(2, 2); return {}


class Estado(EscaneoBase):
    def scan(self): return self.c.get("/v1/sources/google/scan").json()

    def test_cancelar_en_curso(self):
        empezado = threading.Event()
        def colgado(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None, **k):
            progreso(1, 5); empezado.set()
            while not parar(): time.sleep(0.02)
            return {}
        with mock.patch("core.pipeline.sincronizar", side_effect=colgado):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.assertTrue(empezado.wait(5))
            self.assertEqual(self.c.post("/v1/scan/cancel").json()["state"], "cancelled")
            self.assertEqual(self.esperar(jid)["state"], "cancelled")

    def test_cancelar_uno_terminado_no_lo_cambia(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=hecho):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            antes = self.esperar(jid)
        self.assertEqual(antes["state"], "done")
        self.c.post("/v1/scan/cancel")
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json(), antes)
        self.assertEqual(self.scan()["state"], "done")

    def test_sobrevive_a_un_proceso_nuevo(self):
        with mock.patch("core.pipeline.sincronizar", side_effect=hecho):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            self.esperar(jid)
        self.F._JOBS.clear()   # otro proceso (o reinicio): no hay nada en memoria
        st = self.scan()
        self.assertEqual((st["jobId"], st["state"], st["processed"], st["total"]), (jid, "done", 2, 2))
        self.assertEqual(self.c.get(f"/v1/jobs/{jid}").json()["state"], "done")

    def fila_running(self, empezado_hace: float, actualizado_hace: float):
        from core import escaneo
        from core.db import connect
        c = connect(self.path)
        try:
            ahora = time.time()
            escaneo.guardar(c, self.cid, "viejo", {"state": "running", "processed": 1, "total": 9, "found": 0,
                                                    "started": ahora - empezado_hace})
            c.execute("UPDATE escaneos_estado SET actualizado=? WHERE cliente_id=?", (ahora - actualizado_hace, self.cid)); c.commit()
        finally: c.close()

    def test_sin_avanzar_se_da_por_colgado(self):
        self.fila_running(empezado_hace=700, actualizado_hace=self.F.SIN_PROGRESO_S + 30)
        self.assertEqual(self.scan()["state"], "error")

    def test_en_memoria_pasado_el_tope_se_libera(self):
        j = self.F._nuevo(self.cid); j.update(state="running", started=time.time() - self.F.MAX_ESCANEO_S - 120)
        self.F._JOBS["viejo"] = j
        st = self.scan()
        self.assertEqual((st["state"], st.get("error")), ("error", "timeout"))

    # BUG (sin arreglar, a propósito: solo test): una fila 'running' en escaneos_estado que empezó hace más de MAX_ESCANEO_S
    # (900 s) y cuyo hilo, en otra instancia, sigue escribiendo progreso se muestra 'running' hasta core.escaneo.TOPE_DURO_S
    # (1200 s, 653c58f), no hasta los 900 s del tope del escaneo; en memoria (_vigilar) se libera a los 900 + 60 s.
    # Esperado: tras 900 s, 'error' (timeout). Si se alinean los topes, quita @expectedFailure.
    @unittest.expectedFailure
    def test_fila_mas_vieja_que_el_tope_no_queda_running(self):
        self.fila_running(empezado_hace=self.F.MAX_ESCANEO_S + 100, actualizado_hace=5)
        self.assertNotIn(self.scan()["state"], ("running", "queued"))


class Orden(unittest.TestCase):
    def test_cola_lo_recien_bajado_primero_en_su_orden(self):
        from core.pipeline import ordenar_cola
        pend = ["sync/1/a_viejo.pdf", "sync/1/drive_nuevo.pdf", "sync/1/gmail_ayer.pdf", "sync/1/z_otro.pdf"]
        self.assertEqual(ordenar_cola(pend, ["drive_nuevo.pdf", "gmail_ayer.pdf", "no_esta.pdf"]),
                         ["sync/1/drive_nuevo.pdf", "sync/1/gmail_ayer.pdf", "sync/1/a_viejo.pdf", "sync/1/z_otro.pdf"])

    def test_drive_se_pide_de_mas_reciente_a_mas_antiguo(self):
        from integrations import google_sync as G
        drive = mock.MagicMock(); drive.files.return_value.list.return_value.execute.return_value = {"files": []}
        with mock.patch.object(G, "build", return_value=drive): G.sync_drive(mock.MagicMock(), 1, "12345678Z")
        self.assertEqual(drive.files.return_value.list.call_args.kwargs.get("orderBy"), "modifiedTime desc")


if __name__ == "__main__":
    unittest.main()
