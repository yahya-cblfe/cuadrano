"""Un fallo en una fase de Google (login, Drive o Gmail) no se traga en silencio ni salta el resto: las otras fases y la cola
de lo ya descargado se procesan, el escaneo acaba en 'error' con un aviso en espanol y lo leido se conserva; `found` cuenta solo
las filas guardadas por este escaneo. Todo con mocks: sin Google ni IA ni Drive reales."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase

FILES = [{"id": str(i), "name": f"f{i}.pdf", "mimeType": "application/pdf", "size": "10", "modifiedTime": f"2026-09-0{i}T10:00:00.000Z"}
         for i in (1, 2, 3)]
SECRETO = "boom-secreto token=abc123"
DEVUELVE = {"d1.pdf": "gasto", "d2.pdf": "repetida", "gmail_x_a.pdf": "duplicada", "gmail_x_b.pdf": "no es tuya", "gmail_x_c.pdf": "ingreso"}


class Base(EscaneoBase):
    def setUp(self):
        super().setUp()
        from core import storage
        self.storage = storage
        for n in DEVUELVE: storage.guardar(f"sync/{self.cid}/{n}", b"%PDF-" + n.encode())   # lo que ya estaba descargado
        self.llamadas = []

    def tearDown(self):
        for k in self.storage.listar(f"sync/{self.cid}"): self.storage.borrar(k)
        super().tearDown()

    def parches(self, drive=None, gmail=None, login=None):
        import core.pipeline as P
        def proc(ruta, con, cid, *a, **k): self.llamadas.append(("procesar", ruta.name)); return DEVUELVE[ruta.name]
        def dr(*a, **k):
            self.llamadas.append(("drive",))
            if drive is not None: raise drive
            return []
        def gm(*a, **k): self.llamadas.append(("gmail",)); raise gmail
        def gm_ok(*a, **k): self.llamadas.append(("gmail",)); return []
        return [mock.patch.object(P, "procesar", side_effect=proc), mock.patch.object(P, "memoria_alta", return_value=False),
                mock.patch.object(P.config, "sin_sync", return_value=False), mock.patch("core.google_oauth.toca_escanear", return_value=True),
                mock.patch.object(P, "login", side_effect=login) if login else mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])),
                mock.patch.object(P, "sync_drive", side_effect=dr),
                mock.patch.object(P, "sync_gmail", side_effect=gm if gmail is not None else gm_ok)]

    def correr(self, **fallos):
        import contextlib, core.pipeline as P
        logs = []
        con = P.db()
        with contextlib.ExitStack() as st:
            for p in self.parches(**fallos): st.enter_context(p)
            res = P.sincronizar(con, solo=self.cid, log=lambda *a, **k: logs.append(" ".join(str(x) for x in a)))
        con.close(); return res[self.cid], logs


class Pipeline(Base):
    def test_fallo_de_drive_no_salta_gmail_ni_la_cola(self):
        r, logs = self.correr(drive=RuntimeError(SECRETO))
        self.assertEqual([x[0] for x in self.llamadas if x[0] != "procesar"], ["drive", "gmail"])   # Gmail se intenta tras fallar Drive
        self.assertEqual(sorted(x[1] for x in self.llamadas if x[0] == "procesar"), sorted(DEVUELVE))   # la cola entera se procesa
        self.assertEqual((r["procesados"], r["error"], r["fases_error"]), (5, "RuntimeError", ["drive"]))   # parcial: se conserva

    def test_el_registro_lleva_tipo_y_mensaje_de_la_fase(self):
        _, logs = self.correr(drive=RuntimeError("fallo concreto"))
        self.assertTrue(any("drive" in l and "RuntimeError" in l and "fallo concreto" in l for l in logs))

    def test_fallo_de_gmail_conserva_lo_de_drive_y_procesa(self):
        r, _ = self.correr(gmail=ValueError("x"))
        self.assertEqual((r["procesados"], r["error"], r["fases_error"]), (5, "ValueError", ["gmail"]))
        self.assertIn(("drive",), self.llamadas)

    def test_fallo_de_login_procesa_lo_pendiente(self):
        r, _ = self.correr(login=PermissionError("sin acceso"))
        self.assertEqual((r["procesados"], r["fases_error"]), (5, ["login"]))
        self.assertNotIn(("drive",), self.llamadas); self.assertNotIn(("gmail",), self.llamadas)

    def test_sin_fallos_no_hay_error(self):
        r, _ = self.correr()
        self.assertEqual((r["error"], r.get("fases_error")), (None, None))

    def test_nuevas_cuenta_solo_filas_guardadas(self):
        r, _ = self.correr()
        # gasto + ingreso guardan fila; 'repetida', 'duplicada' y 'no es tuya' no
        self.assertEqual((r["procesados"], r["nuevas"]), (5, 2))


class Api(Base):
    def lanzar(self, **fallos):
        import contextlib
        with contextlib.ExitStack() as st:
            for p in self.parches(**fallos): st.enter_context(p)
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]
            return jid, self.esperar(jid)

    def test_el_trabajo_acaba_en_error_con_aviso_en_espanol_y_conserva_lo_leido(self):
        jid, st = self.lanzar(drive=RuntimeError(SECRETO))
        self.assertEqual(st["state"], "error")
        self.assertIn("Google Drive", st["error"]); self.assertIn("vuelve a escanear", st["error"])
        self.assertNotIn("boom", st["error"]); self.assertNotIn("abc123", st["error"]); self.assertNotIn("RuntimeError", st["error"])
        self.assertEqual((st["processed"], st["total"], st["found"]), (5, 5, 2))   # procesados 5, filas nuevas solo 2
        self.F._JOBS.clear()   # recarga: el estado guardado dice lo mismo
        s2 = self.c.get("/v1/sources/google/scan").json()
        self.assertEqual((s2["state"], s2["error"], s2["found"]), ("error", st["error"], 2))
        self.assertIn(("gmail",), self.llamadas)

    def test_avisos_por_fase(self):
        self.assertIn("conectar con tu cuenta de Google", self.F._mensaje_error({"fases_error": ["login"]}))
        self.assertIn("tu Gmail", self.F._mensaje_error({"fases_error": ["gmail"]}))
        m = self.F._mensaje_error({"fases_error": ["drive", "gmail"]}); self.assertIn("tu Google Drive y tu Gmail", m)
        self.assertIn("no ha podido terminar", self.F._mensaje_error({}))

    def test_sin_fallos_acaba_en_done_y_found_cuenta_inserciones(self):
        jid, st = self.lanzar()
        self.assertEqual((st["state"], st["found"], st["processed"]), ("done", 2, 5))

    def test_error_inesperado_acaba_en_error_sin_texto_crudo_y_se_registra(self):
        import core.pipeline as P
        with mock.patch.object(P, "sincronizar", side_effect=RuntimeError(SECRETO)), mock.patch("builtins.print") as p:
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; st = self.esperar(jid)
        self.assertEqual((st["state"], st["error"]), ("error", "RuntimeError"))   # solo el tipo, nunca el mensaje
        self.assertTrue(any("RuntimeError" in " ".join(map(str, c.args)) for c in p.call_args_list))

    def test_el_hilo_pasa_un_log_real(self):
        import core.pipeline as P
        visto = {}
        def falso(c, solo=None, log=None, parar=None, ceder=0.0, progreso=None):
            visto["log"] = log; return {}
        with mock.patch.object(P, "sincronizar", side_effect=falso):
            jid = self.c.post("/v1/sources/google/sync").json()["jobId"]; self.esperar(jid)
        self.assertIs(visto["log"], self.F._log)
        with mock.patch("builtins.print") as p: visto["log"]("hola", flush=True)
        p.assert_called_once_with("hola", flush=True)


class SyncDrive(Base):
    def _drive(self, **parches):
        from integrations import google_sync as G
        drive = mock.MagicMock()
        drive.files.return_value.list.side_effect = lambda **kw: SimpleNamespace(execute=lambda: {"files": list(FILES)})
        return G, drive

    def test_fallo_en_la_consulta_de_marcas_salta_solo_ese_fichero(self):
        G, drive = self._drive(); llamadas = []
        def marca(k):
            llamadas.append(k)
            if len(llamadas) == 1: raise OSError("marcas caidas")
            return False
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")), \
             mock.patch.object(G.storage, "descartado", side_effect=marca), mock.patch.object(G.storage, "existe", return_value=False), \
             mock.patch("builtins.print") as p:
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674")
        self.assertEqual(len(nuevos), 2)   # el primero fallo, los otros dos se bajaron
        self.assertTrue(any("Saltada" in str(c.args[0]) for c in p.call_args_list))
        for n in nuevos: self.storage.borrar(f"sync/{self.cid}/{n}")

    def test_una_linea_de_resumen_por_fase(self):
        G, drive = self._drive()
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")), \
             mock.patch.object(G.storage, "existe", side_effect=lambda k: k.endswith("f1.pdf")), mock.patch("builtins.print") as p:
            nuevos = G.sync_drive(mock.MagicMock(), self.cid, "B12345674")
        resumen = [c.args[0] for c in p.call_args_list if str(c.args[0]).startswith("Drive:")]
        self.assertEqual(len(resumen), 1)
        self.assertIn("3 listados", resumen[0]); self.assertIn("1 ya procesados o descartados", resumen[0])
        self.assertIn("2 descargados", resumen[0]); self.assertIn("0 con error", resumen[0])
        for n in nuevos: self.storage.borrar(f"sync/{self.cid}/{n}")


if __name__ == "__main__":
    unittest.main()
