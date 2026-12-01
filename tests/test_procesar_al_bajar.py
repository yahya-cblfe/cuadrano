"""Cada fichero que Drive/Gmail acaba de bajar se procesa al momento (no al final de todo): cancelar a mitad conserva lo ya
guardado. Misma ingesta y commit por fichero, mismo orden (m\u00e1s reciente primero), parar() respetado, plan Gratis, sin procesar
dos veces el mismo fichero (la pasada final solo lleva lo pendiente) y sin transacci\u00f3n abierta mientras se baja. Todo con mocks."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""; _os_env.environ.setdefault("SCAN_PARALELO", "1")
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase
from test_fase_escaneo import FILES


class AlBajar(EscaneoBase):
    def setUp(self):
        super().setUp()
        from core import storage
        self.storage = storage; self.ev = []; self.abiertas = []

    def tearDown(self):
        for k in self.storage.listar(f"sync/{self.cid}"): self.storage.borrar(k)
        super().tearDown()

    def poner(self, *nombres):
        for n in nombres: self.storage.guardar(f"sync/{self.cid}/{n}", b"%PDF-" + n.encode())

    def correr(self, drive, gmail=None, parar=None, pro=True, procesar=None, progreso=None):
        import contextlib, core.pipeline as P
        con = P.db()
        def proc(ruta, *a, **k):
            self.ev.append(("procesar", ruta.name))
            return procesar(ruta.name) if procesar else "ingreso"
        def dr(creds, cid, nif, **kw):
            self.abiertas.append(getattr(con, "in_transaction", False))
            return drive(kw)
        with contextlib.ExitStack() as st:
            for p in (mock.patch.object(P, "procesar", side_effect=proc), mock.patch.object(P, "memoria_alta", return_value=False),
                      mock.patch.object(P.config, "sin_sync", return_value=False), mock.patch("core.google_oauth.toca_escanear", return_value=True),
                      mock.patch("core.google_oauth.es_pro", return_value=pro),
                      mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])),
                      mock.patch.object(P, "sync_drive", side_effect=dr),
                      mock.patch.object(P, "sync_gmail", side_effect=lambda *a, **k: gmail(k) if gmail else []),
                      mock.patch.object(P, "marcar_sync", side_effect=lambda c, cid, f: self.ev.append(("marca", f)))):
                st.enter_context(p)
            res = P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, parar=parar, progreso=progreso)
        con.close(); return res[self.cid]

    def bajar(self, kw, nombres, dejar=None):
        """Simula a sync_drive: baja cada fichero y avisa con alnuevo, como el real."""
        from integrations.google_sync import Nuevos
        out = Nuevos()
        for n in nombres:
            if kw["parar"](): out.completo = False; break
            self.ev.append(("baja", n)); out.append(n); kw["alnuevo"](n)
        self.ev.append(("fin_drive",)); return out

    def test_se_procesa_cada_fichero_nada_mas_bajarlo(self):
        self.poner("d1.pdf", "d2.pdf", "d3.pdf")
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf", "d2.pdf", "d3.pdf"]))
        self.assertEqual(self.ev[:7], [("baja", "d1.pdf"), ("procesar", "d1.pdf"), ("baja", "d2.pdf"), ("procesar", "d2.pdf"),
                                       ("baja", "d3.pdf"), ("procesar", "d3.pdf"), ("fin_drive",)])   # intercalado y de m\u00e1s reciente a m\u00e1s antiguo
        self.assertEqual([e for e in self.ev if e[0] == "procesar"], [("procesar", n) for n in ("d1.pdf", "d2.pdf", "d3.pdf")])   # ni una vez de m\u00e1s
        self.assertEqual((r["procesados"], r["nuevas"]), (3, 3)); self.assertIn(("marca", "drive"), self.ev)

    def test_la_pasada_final_solo_lleva_lo_pendiente(self):
        self.poner("d1.pdf", "viejo.pdf", "upload_x.pdf")   # los dos \u00faltimos ya estaban en sync/ sin fila
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf"]))
        self.assertEqual(sorted(e[1] for e in self.ev if e[0] == "procesar"), ["d1.pdf", "upload_x.pdf", "viejo.pdf"])
        self.assertEqual(self.ev.index(("procesar", "d1.pdf")), 1)   # el bajado, primero y al momento
        self.assertEqual(r["procesados"], 3)

    def test_found_en_vivo_durante_la_bajada(self):
        self.poner("d1.pdf", "d2.pdf"); vistas = []
        class Prog:
            def __call__(self, h, t): pass
            def guardadas(self, n): vistas.append((n, len(self_ev)))
        self_ev = self.ev
        def drive(kw): out = self.bajar(kw, ["d1.pdf", "d2.pdf"]); return out
        self.correr(drive, progreso=Prog())
        self.assertEqual([v[0] for v in vistas], [1, 2])
        self.assertLess(vistas[0][1], 5)   # la primera guardada se cuenta antes de acabar de bajar (no al final)

    def test_cancelar_a_mitad_conserva_lo_guardado_y_no_marca(self):
        self.poner("d1.pdf", "d2.pdf", "d3.pdf", "d4.pdf")
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf", "d2.pdf", "d3.pdf", "d4.pdf"]), parar=lambda: len([e for e in self.ev if e[0] == "procesar"]) >= 2)
        self.assertEqual([e[1] for e in self.ev if e[0] == "procesar"], ["d1.pdf", "d2.pdf"])   # lo guardado antes de cancelar, y solo eso
        self.assertEqual(r["nuevas"], 2); self.assertTrue(r.get("pendientes")); self.assertNotIn(("marca", "drive"), self.ev)
        self.assertNotIn(("baja", "d3.pdf"), self.ev)   # y ya no se baja m\u00e1s

    def test_limite_de_ia_al_bajar_para_todo_y_deja_el_resto_pendiente(self):
        from core.ia_limites import LimiteIA
        self.poner("d1.pdf", "d2.pdf", "d3.pdf"); gm = []
        def procesar(n):
            if n == "d2.pdf": raise LimiteIA("tope")
            return "gasto"
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf", "d2.pdf", "d3.pdf"]), gmail=lambda kw: gm.append(1) or [], procesar=procesar)
        self.assertEqual([e[1] for e in self.ev if e[0] == "procesar"], ["d1.pdf", "d2.pdf"])   # sin pasada final ni m\u00e1s bajadas
        self.assertEqual((r["nuevas"], r.get("pendientes")), (1, True)); self.assertEqual(gm, [])   # Gmail ni se intenta
        self.assertIn("d3.pdf", [k.rsplit("/", 1)[-1] for k in self.storage.listar(f"sync/{self.cid}")])   # sigue en sync/ para la pr\u00f3xima

    def test_error_en_un_fichero_no_se_repite_en_la_pasada_final(self):
        self.poner("d1.pdf", "d2.pdf")
        def procesar(n):
            if n == "d1.pdf": raise ValueError("ilegible")
            return "gasto"
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf", "d2.pdf"]), procesar=procesar)
        self.assertEqual([e[1] for e in self.ev if e[0] == "procesar"], ["d1.pdf", "d2.pdf"])   # una vez cada uno, aunque d1 fallara
        self.assertEqual(r["nuevas"], 1)

    def test_en_paralelo_cada_uno_una_vez_y_mas_rapido(self):
        """SCAN_PARALELO=3: los 6 ficheros se procesan una sola vez, cuentan todos y tarda bastante menos que en serie."""
        import threading, time
        nombres = [f"p{i}.pdf" for i in range(6)]
        self.poner(*nombres)
        hilos, ahora, maximo, mx = set(), [0], [0], threading.Lock()
        def procesar(n):
            with mx: ahora[0] += 1; maximo[0] = max(maximo[0], ahora[0])
            hilos.add(threading.current_thread().name); time.sleep(0.3)
            with mx: ahora[0] -= 1
            return "gasto"
        with mock.patch.dict(os.environ, {"SCAN_PARALELO": "3"}):
            r = self.correr(lambda kw: self.bajar(kw, nombres), procesar=procesar)
        self.assertEqual(sorted(e[1] for e in self.ev if e[0] == "procesar"), nombres)
        self.assertEqual(r["nuevas"], 6); self.assertGreater(len(hilos), 1)
        self.assertGreater(maximo[0], 1); self.assertLessEqual(maximo[0], 3)   # a la vez, pero nunca más de 3

    def test_plan_gratis_no_procesa_lo_de_drive_ni_gmail(self):
        self.poner("d1.pdf", "gmail_x_a.pdf", "upload_x.pdf")
        r = self.correr(lambda kw: self.bajar(kw, ["d1.pdf", "gmail_x_a.pdf"]), pro=False)
        self.assertEqual([e[1] for e in self.ev if e[0] == "procesar"], ["upload_x.pdf"])   # lo de Drive/Gmail espera (sin borrarse)
        self.assertEqual(sorted(k.rsplit("/", 1)[-1] for k in self.storage.listar(f"sync/{self.cid}")), ["d1.pdf", "gmail_x_a.pdf", "upload_x.pdf"])

    def test_sin_transaccion_abierta_al_bajar_el_siguiente(self):
        self.poner("d1.pdf", "d2.pdf"); estados = []
        def drive(kw):
            from integrations.google_sync import Nuevos
            import core.pipeline as P
            out = Nuevos()
            for n in ("d1.pdf", "d2.pdf"):
                out.append(n); kw["alnuevo"](n)
            return out
        con_real = []
        import core.pipeline as P
        orig = P.db
        def db(*a, **k):
            c = orig(*a, **k); con_real.append(c); return c
        with mock.patch.object(P, "db", side_effect=db):
            fallo = []
            def drive2(kw):
                out = drive(kw); estados.append(getattr(con_real[0], "in_transaction", None)); return out
            self.correr(drive2)
        self.assertIn(estados[0], (False, None))   # tras procesar al bajar, la conexi\u00f3n queda sin transacci\u00f3n abierta

    def test_el_sync_real_avisa_de_cada_fichero_bajado(self):
        from integrations import google_sync as G
        drive = mock.MagicMock(); avisos = []
        drive.files.return_value.list.side_effect = lambda **k: SimpleNamespace(execute=lambda: {"files": list(FILES)})
        def alnuevo(n): avisos.append((n, self.storage.existe(f"sync/{self.cid}/{n}")))
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")):
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674", alnuevo=alnuevo)
        self.assertEqual([a[0] for a in avisos], list(nuevos)); self.assertTrue(all(a[1] for a in avisos))   # ya subido cuando se avisa


if __name__ == "__main__":
    unittest.main()