"""Telegram: acuse inmediato 'Recibida' (en cola / procesando) antes de descargar, ingest_file en un hilo (el bucle no se
bloquea), resultado despues, Gratis sin acuse y un solo log por mensaje. Solo mocks: sin red, sin token, sin IA."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import asyncio, os, sys, threading, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from core import auth
from test_api import Base


class Recibida(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        from integrations import telegram_bot as T
        self.T = T
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (99, self.cid))
        self.orden = []

    def msg(self, nombre="f.pdf"):
        async def get_file():
            self.orden.append("descarga"); return SimpleNamespace(download_to_drive=mock.AsyncMock())
        doc = SimpleNamespace(file_name=nombre, get_file=get_file)
        aviso = SimpleNamespace(edit_text=mock.AsyncMock())
        async def reply(texto): self.orden.append("resp:" + texto); return aviso
        m = SimpleNamespace(chat_id=99, reply_text=mock.AsyncMock(side_effect=reply), document=doc, photo=None)
        m.aviso = aviso; return m

    def upd(self, m): return SimpleNamespace(message=m)

    def test_acuse_antes_de_descargar_y_resultado_despues(self):
        m = self.msg()
        def ing(cid, ruta, origen=None, con=None): self.orden.append("ingest"); return {"estado": "duplicado"}
        with mock.patch.object(self.T, "ingest_file", side_effect=ing), mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(self.upd(m), None))
        self.assertEqual(self.orden[0], "resp:\U0001f4e5 Recibida: procesando\u2026")
        self.assertEqual(self.orden[1:3], ["descarga", "ingest"])
        self.assertIn("Ya la ten", self.orden[3]); self.assertEqual(len(self.orden), 4)

    def test_ingest_en_hilo_el_bucle_no_se_bloquea_y_el_segundo_queda_en_cola(self):
        ev, calls, hilos = threading.Event(), [], []
        def ing(cid, ruta, origen=None, con=None):
            n = sum(1 for x in calls if x[0] == "ini"); calls.append(("ini", n)); hilos.append(threading.get_ident())
            if n == 0: self.assertTrue(ev.wait(5), "el bucle de eventos estaba bloqueado: el segundo mensaje no recibio acuse")
            calls.append(("fin", n)); return {"estado": "duplicado"}
        m1, m2 = self.msg("a.pdf"), self.msg("b.pdf")
        async def reply2(texto):
            self.orden.append("resp2:" + texto)
            if "en cola" in texto: ev.set()   # el segundo ya tiene su acuse mientras el primero sigue procesando
            return m2.aviso
        m2.reply_text = mock.AsyncMock(side_effect=reply2)
        async def ambos():
            await asyncio.gather(self.T.recibir(self.upd(m1), None), self.T.recibir(self.upd(m2), None))
        with mock.patch.object(self.T, "ingest_file", side_effect=ing), mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(ambos())
        self.assertNotIn(threading.get_ident(), hilos)                     # en un hilo aparte
        self.assertEqual(calls, [("ini", 0), ("fin", 0), ("ini", 1), ("fin", 1)])   # de uno en uno
        self.assertIn("resp:\U0001f4e5 Recibida: procesando\u2026", self.orden)
        self.assertIn("resp2:\U0001f4e5 Recibida: en cola\u2026", self.orden)
        m2.aviso.edit_text.assert_awaited_once_with("\U0001f4e5 Recibida: procesando\u2026")   # cuando le toca
        self.assertTrue(any(o.startswith("resp2:") and "Ya la ten" in o for o in self.orden))   # y su resultado

    def test_gratis_sin_acuse_ni_descarga(self):
        self.sql("UPDATE pruebas_pro SET inicio=inicio-?", (30 * 86400,)); m = self.msg()
        with mock.patch.object(self.T, "ingest_file") as ing:
            asyncio.run(self.T.recibir(self.upd(m), None))
        ing.assert_not_called(); self.assertEqual(len(self.orden), 1)
        self.assertIn("app.cuadrano.com", self.orden[0]); self.assertNotIn("Recibida", self.orden[0])

    def test_formato_no_soportado_sin_acuse(self):
        m = self.msg("virus.exe")
        with mock.patch.object(self.T, "ingest_file") as ing:
            asyncio.run(self.T.recibir(self.upd(m), None))
        ing.assert_not_called(); self.assertEqual(self.orden, ["resp:\u274c Descartada: formato no soportado"])

    def test_si_falla_el_acuse_se_procesa_igual(self):
        m = self.msg(); llamadas = []
        async def reply(texto):
            llamadas.append(texto)
            if len(llamadas) == 1: raise RuntimeError("red")
        m.reply_text = mock.AsyncMock(side_effect=reply)
        with mock.patch.object(self.T, "ingest_file", return_value={"estado": "duplicado"}) as ing, mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(self.upd(m), None))
        ing.assert_called_once(); self.assertIn("Ya la ten", llamadas[-1])

    def test_error_en_ingest_responde_error_y_libera_el_turno(self):
        m = self.msg()
        with mock.patch.object(self.T, "ingest_file", side_effect=RuntimeError("x")), mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(self.upd(m), None))
        self.assertIn("Error al procesar", self.orden[-1])
        m2 = self.msg()
        with mock.patch.object(self.T, "ingest_file", return_value={"estado": "duplicado"}), mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(self.upd(m2), None))
        self.assertFalse(any("en cola" in o for o in self.orden))

    def test_un_log_por_mensaje_sin_contenido(self):
        m = self.msg("secreto_nif.pdf")
        with mock.patch.object(self.T, "ingest_file", return_value={"estado": "duplicado"}), mock.patch.object(self.T, "marcar_sync"), \
             self.assertLogs("telegram_bot", "INFO") as lg:
            asyncio.run(self.T.recibir(self.upd(m), None))
        llegada = [r.getMessage() for r in lg.records if "recibido" in r.getMessage()]
        self.assertEqual(llegada, ["telegram: mensaje recibido (documento)"])   # sin nombre de fichero, sin chat, sin token


if __name__ == "__main__":
    unittest.main()
