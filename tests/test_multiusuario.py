"""Varios usuarios a la vez: la pasada de cada hora lleva varias cuentas en paralelo (cada una una sola vez, las que más
tiempo llevan sin escanear primero, un fallo no para a las demás, parar() corta); el tope de llamadas a la IA del proceso se
respeta; los escaneos manuales esperan su turno por instancia. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, tempfile, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.pipeline as P
from core import llm
from core.db import connect, init_db


class PasadaHoraria(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "m.db"); init_db(connect(self.db)).close()
        e = mock.patch.dict(os.environ, {"FACTURAS_DB": self.db, "SYNC_CUENTAS_PARALELO": "4"}); e.start(); self.addCleanup(e.stop)
        c = connect(self.db)
        for i in range(1, 11):   # 10 cuentas; la 7 nunca escaneada, la 3 la más reciente
            c.execute("INSERT INTO clientes (id, nombre, nif, last_sync) VALUES (?,?,?,?)",
                      (i, f"C{i}", f"{i:08d}Z", None if i == 7 else f"2026-10-24T0{9 if i == 3 else 1}:00:00"))
        c.commit(); c.close()

    def correr(self, fallo=None, parar=None):
        vistos, ahora, maximo, mx = [], [0], [0], threading.Lock()
        def una(c, solo=None, log=print, parar=None, manual=None, **k):
            assert manual is False   # la pasada horaria respeta la hora elegida por cada cuenta
            with mx: vistos.append(solo); ahora[0] += 1; maximo[0] = max(maximo[0], ahora[0])
            time.sleep(0.05)
            with mx: ahora[0] -= 1
            if solo == fallo: raise RuntimeError("cuenta rota")
            return {solo: {"procesados": 1, "nuevas": 1, "error": None}}
        c = connect(self.db)
        try:
            with mock.patch.object(P, "sincronizar", side_effect=una):
                res = P.sincronizar_todos(c, log=lambda *a, **k: None, parar=parar)
        finally: c.close()
        return res, vistos, maximo[0]

    def test_todas_una_vez_en_paralelo_y_en_orden_justo(self):
        res, vistos, maximo = self.correr()
        self.assertEqual(sorted(vistos), list(range(1, 11))); self.assertEqual(len(res), 10)
        self.assertIn(7, vistos[:4])   # la que nunca se escaneó, en la primera tanda
        self.assertNotIn(3, vistos[:4])  # la más reciente no entra en la primera tanda
        self.assertGreater(maximo, 1); self.assertLessEqual(maximo, 4)

    def test_una_cuenta_rota_no_para_a_las_demas(self):
        res, vistos, _ = self.correr(fallo=5)
        self.assertEqual(len(vistos), 10); self.assertEqual(res[5]["error"], "RuntimeError")
        self.assertEqual(sum(1 for r in res.values() if not r["error"]), 9)

    def test_parar_corta(self):
        res, vistos, _ = self.correr(parar=lambda: True)
        self.assertEqual(vistos, [])


class TopeDeIA(unittest.TestCase):
    def test_nunca_mas_llamadas_de_las_permitidas(self):
        ahora, maximo, mx = [0], [0], threading.Lock()
        def lenta(*a, **k):
            with mx: ahora[0] += 1; maximo[0] = max(maximo[0], ahora[0])
            time.sleep(0.05)
            with mx: ahora[0] -= 1
            return {"total": "1"}
        with mock.patch.object(llm, "_CUPO", threading.BoundedSemaphore(3)), mock.patch.object(llm, "_extraer", side_effect=lenta):
            hs = [threading.Thread(target=llm.extraer, args=("t", "p")) for _ in range(12)]
            for h in hs: h.start()
            for h in hs: h.join()
        self.assertEqual(maximo[0], 3)


class EscaneosManuales(unittest.TestCase):
    def test_esperan_su_turno_y_cancelar_en_cola_lo_saca(self):
        from api import fuentes as F
        corriendo, maximo, mx = [0], [0], threading.Lock()
        def escanear(jid, cid):
            with mx: corriendo[0] += 1; maximo[0] = max(maximo[0], corriendo[0])
            time.sleep(0.3)
            with mx: corriendo[0] -= 1
        jobs = {f"j{i}": {"cid": i, "state": "queued", "cancelar": False, "ts": time.time(), "started": time.time()} for i in range(6)}
        jobs["j5"]["cancelar"] = True   # cancelado mientras espera: no llega a escanear
        llamados = []
        with mock.patch.object(F, "_TURNOS", threading.BoundedSemaphore(2)), mock.patch.dict(F._JOBS, jobs, clear=True), \
             mock.patch.object(F, "_escanear", side_effect=lambda jid, cid: (llamados.append(jid), escanear(jid, cid))):
            hs = [threading.Thread(target=F._trabajo, args=(jid, j["cid"])) for jid, j in jobs.items()]
            for h in hs: h.start()
            for h in hs: h.join(10)
        self.assertEqual(maximo[0], 2); self.assertEqual(sorted(llamados), [f"j{i}" for i in range(5)])


if __name__ == "__main__":
    unittest.main()
