"""IA saturada (429/503 de Vertex tras reintentar): el documento no se pierde ni va a revisar; queda en sync/<cid>/ y la
sincronización de cada hora lo vuelve a leer, también con el escaneo de Google en pausa. BD temporal, nunca facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""; _os_env.environ.setdefault("SCAN_PARALELO", "1")   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core.pipeline as P
from core import auth, llm, storage
from core.db import connect, init_db


class Saturada(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "s.db"); init_db(connect(self.path)).close()
        self.env = mock.patch.dict(os.environ, {"FACTURAS_DB": self.path, "GOOGLE_SCAN": "off"}); self.env.start()
        self.con = init_db(connect(self.path))
        uid = auth.register("ana@gmail.com", "contraseña123", "12345678Z", db=self.path)
        self.cid = self.con.execute("SELECT cliente_id FROM usuarios WHERE id=?", (uid,)).fetchone()[0]
        self.f = Path(tempfile.mkdtemp()) / "f.pdf"; self.f.write_bytes(b"%PDF-1.4 saturada")

    def tearDown(self):
        for k in storage.listar(f"sync/{self.cid}"): storage.borrar(k)
        self.con.close(); self.env.stop()

    def test_deteccion(self):
        e = type("ClientError", (Exception,), {"code": 429})("429 RESOURCE_EXHAUSTED")
        self.assertTrue(llm.saturada(e)); self.assertFalse(llm.saturada(ValueError("otra cosa")))

    def test_queda_pendiente_y_se_lee_en_la_siguiente_hora(self):
        with mock.patch.object(P, "procesar", side_effect=llm.IASaturada("429")):
            r = P.ingest_file(self.cid, self.f, origen="email", con=self.con)
        self.assertEqual(r["estado"], "pendiente"); self.assertIn("próxima hora", r["motivo"])
        self.assertEqual(len(storage.listar(f"sync/{self.cid}")), 1)   # el fichero sigue guardado
        with mock.patch.object(P, "procesar", return_value="gasto") as proc:   # GOOGLE_SCAN apagado y sin IMAP: igual se lee
            res = P.sincronizar(self.con, log=lambda *a, **k: None)
        proc.assert_called_once(); self.assertEqual(res[self.cid]["procesados"], 1)

    def test_la_sync_no_insiste_si_sigue_saturada(self):
        for i in range(3):
            g = Path(tempfile.mkdtemp()) / f"g{i}.pdf"; g.write_bytes(b"%PDF-1.4 " + bytes([i]))
            storage.guardar_fichero(f"sync/{self.cid}/email_{i}_{g.name}", g)
        with mock.patch.object(P, "procesar", side_effect=llm.IASaturada("429")) as proc:
            res = P.sincronizar(self.con, log=lambda *a, **k: None)
        self.assertEqual(proc.call_count, 1); self.assertTrue(res[self.cid]["pendientes"])

    def test_segunda_lectura_saturada_no_manda_a_revisar(self):
        from core import motor
        with mock.patch.object(llm, "extraer", side_effect=llm.IASaturada("429")):
            with self.assertRaises(llm.IASaturada): motor._verificar({}, self.f)


class EsperaYReintenta(unittest.TestCase):
    """Con la IA saturada se espera y se vuelve a leer el MISMO documento antes de rendirse (antes un 429 paraba el escaneo
    y había que pulsar «Escanear ahora» otra vez); un 504 (no respondió a tiempo) cuenta como saturada, no como error."""
    def setUp(self):
        e = mock.patch.dict(os.environ, {"LLM_PROVIDER": "vertex", "FACTURAS_TESTING": "0", "GEMINI_MODEL_RESERVA": "off"}); e.start(); self.addCleanup(e.stop)
        self.sleep = mock.patch("time.sleep"); self.dormir = self.sleep.start(); self.addCleanup(self.sleep.stop)

    def err(self, code):
        return type("APIError", (Exception,), {"code": code})(f"{code} {'DEADLINE_EXCEEDED' if code == 504 else 'RESOURCE_EXHAUSTED'}")

    def test_sale_bien_al_segundo_intento(self):
        with mock.patch.object(llm, "_vertex", side_effect=[self.err(429), ({"total": "1"}, (1, 1))]) as v:
            self.assertEqual(llm.extraer("texto", "p: "), {"total": "1"})
        self.assertEqual(v.call_count, 2); self.dormir.assert_called_once_with(llm.ESPERAS_SATURADA[0])

    def test_504_es_saturada_y_se_rinde_tras_las_esperas(self):
        self.assertTrue(llm.saturada(self.err(504)))
        with mock.patch.object(llm, "_vertex", side_effect=self.err(504)) as v:
            with self.assertRaises(llm.IASaturada): llm.extraer("texto", "p: ")
        self.assertEqual(v.call_count, len(llm.ESPERAS_SATURADA) + 1)

    def test_otro_error_no_espera(self):
        with mock.patch.object(llm, "_vertex", side_effect=ValueError("json roto")):
            with self.assertRaises(ValueError): llm.extraer("texto", "p: ")
        self.dormir.assert_not_called()

    def test_reserva_sin_esperar(self):
        with mock.patch.dict(os.environ, {"GEMINI_MODEL_RESERVA": "gemini-3.5-flash"}), \
             mock.patch.object(llm, "_vertex", side_effect=[self.err(429), ({"total": "2"}, (1, 1))]) as v:
            self.assertEqual(llm.extraer("texto", "p: "), {"total": "2"})
        self.assertEqual(v.call_args_list[1].args[-1], "gemini-3.5-flash"); self.dormir.assert_not_called()

    def test_tiempo_por_intento(self):
        self.assertLessEqual(llm.TIMEOUT_MS, 45_000)


if __name__ == "__main__":
    unittest.main()
