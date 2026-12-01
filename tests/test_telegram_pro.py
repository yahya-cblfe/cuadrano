"""Telegram es del plan Pro: el enlace de vinculación y el bot responden con una invitación a Pro a las cuentas Gratis, sin
vincular ni procesar ficheros; lo ya vinculado queda en pausa y se reanuda al volver a ser Pro. BD temporal, sin red."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import asyncio, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from core import auth
from test_api import Base

MSG = "Disponible solo en el plan Pro"



class Tg(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        from integrations import telegram_bot as T
        self.T = T

    def gratis(self): self.sql("UPDATE pruebas_pro SET inicio=inicio-?", (30 * 86400,))
    def pro(self): auth.set_plan(self.u["id"], "pro", db=self.path)
    def sin_pro(self): auth.set_plan(self.u["id"], "free", db=self.path)

    def msg(self, chat=99):
        archivo = SimpleNamespace(download_to_drive=mock.AsyncMock())
        doc = SimpleNamespace(file_name="f.pdf", get_file=mock.AsyncMock(return_value=archivo))
        return SimpleNamespace(chat_id=chat, reply_text=mock.AsyncMock(), document=doc, photo=None)

    def enlazar(self, chat=99):
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (chat, self.cid))

    def codigo(self):
        from core.pipeline import codigo_telegram, db
        c = db()
        try: return codigo_telegram(c, self.cid)
        finally: c.close()

    def start(self, m, cod=None):
        asyncio.run(self.T.start(SimpleNamespace(message=m), SimpleNamespace(args=[cod] if cod else [])))

    def recibir(self, m):
        with mock.patch.object(self.T, "ingest_file", return_value={"estado": "duplicado"}) as ing, mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(SimpleNamespace(message=m), None))
        return ing

    def test_ruta_de_enlace_403_a_gratis(self):
        self.gratis()
        with mock.patch("core.pipeline.crear_enlace_telegram", return_value="https://t.me/bot?start=abc") as mk:
            r = self.c.post("/v1/sources/telegram/link")
            self.assertEqual((r.status_code, r.json()["error"]["code"], r.json()["error"]["message_es"]), (403, "plan_required", MSG))
            mk.assert_not_called()
            self.pro(); r = self.c.post("/v1/sources/telegram/link")
        self.assertEqual((r.status_code, r.json()), (200, {"url": "https://t.me/bot?start=abc", "groupUrl": "https://t.me/bot?startgroup=abc", "code": "abc"}))

    def test_prueba_de_14_dias_puede_vincular(self):
        with mock.patch("core.pipeline.crear_enlace_telegram", return_value="https://t.me/bot?start=abc"):
            self.assertEqual(self.c.post("/v1/sources/telegram/link").status_code, 200)

    def test_start_gratis_no_vincula_y_no_gasta_el_codigo(self):
        cod = self.codigo(); self.gratis(); m = self.msg()
        self.start(m, cod)
        texto = m.reply_text.call_args.args[0]
        self.assertIn("plan Pro", texto); self.assertIn("app.cuadrano.com", texto)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_chats")[0][0], 0)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_codigos")[0][0], 1)
        self.pro(); m2 = self.msg(); self.start(m2, cod)   # al hacerse Pro, el mismo código vale
        self.assertIn("vinculado", m2.reply_text.call_args.args[0]); self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_chats")[0][0], 1)

    def test_ficheros_de_gratis_no_se_procesan_y_se_reanuda(self):
        self.enlazar(); self.gratis(); m = self.msg()
        ing = self.recibir(m)
        ing.assert_not_called(); m.document.get_file.assert_not_called()
        self.assertIn("app.cuadrano.com", m.reply_text.call_args.args[0])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_chats")[0][0], 1)   # la vinculación sigue ahí
        m2 = self.msg(); self.pro(); ing = self.recibir(m2)   # vuelve a ser Pro: se reanuda
        ing.assert_called_once(); self.assertIn("Ya la ten", m2.reply_text.call_args.args[0])
        self.sin_pro(); m3 = self.msg(); self.assertEqual(self.recibir(m3).call_count, 0)   # y se pausa otra vez

    def test_chat_ya_vinculado_de_gratis_en_start(self):
        self.enlazar(); self.gratis(); m = self.msg(); self.start(m)
        self.assertIn("plan Pro", m.reply_text.call_args.args[0])

    def test_fuentes_telegram_bloqueada_para_gratis(self):
        self.enlazar(); self.gratis()
        s = {x["id"]: x for x in self.c.get("/v1/sources").json()}["telegram"]
        self.assertEqual((s["locked"], s["active"], s["detail"]), (True, False, MSG))


if __name__ == "__main__":
    unittest.main()
