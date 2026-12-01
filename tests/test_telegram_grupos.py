"""Telegram en grupos: el mismo código (?startgroup=) vincula el grupo a la cuenta, solo Pro.
Modo privacidad: el bot reacciona a fotos, PDFs, /start y menciones; el resto del chat no. BD temporal, sin red."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import asyncio, os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_api import Base

GRUPO = -1001234567890


class Grupos(Base):
    def setUp(self):
        super().setUp()
        self.u = self.alta(); self.cid = self.u["cliente_id"]
        from integrations import telegram_bot as T
        self.T = T
        self.user = mock.patch.dict(os.environ, {"TELEGRAM_BOT_USERNAME": "CuadranoBot"})
        self.user.start()

    def tearDown(self):
        self.user.stop(); super().tearDown()

    def gratis(self): self.sql("UPDATE pruebas_pro SET inicio=inicio-?", (30 * 86400,))

    def msg(self, chat=GRUPO, tipo="supergroup", text="", doc=True):
        archivo = SimpleNamespace(download_to_drive=mock.AsyncMock())
        documento = SimpleNamespace(file_name="f.pdf", get_file=mock.AsyncMock(return_value=archivo)) if doc else None
        return SimpleNamespace(chat_id=chat, chat=SimpleNamespace(type=tipo), text=text, entities=[],
                                reply_text=mock.AsyncMock(), document=documento, photo=None)

    def codigo(self):
        from core.pipeline import codigo_telegram, db
        c = db()
        try: return codigo_telegram(c, self.cid)
        finally: c.close()

    def start(self, m, cod=None):
        asyncio.run(self.T.start(SimpleNamespace(message=m), SimpleNamespace(args=[cod] if cod else [])))

    def test_enlace_de_grupo_solo_pro_y_mismo_codigo(self):
        from core import auth
        from core.pipeline import crear_enlace_telegram, url_grupo_telegram
        self.gratis()
        self.assertEqual(self.c.post("/v1/sources/telegram/link").status_code, 403)
        auth.set_plan(self.u["id"], "pro", db=self.path)
        with mock.patch("core.pipeline.crear_enlace_telegram", return_value="https://t.me/CuadranoBot?start=abc") as mk:
            r = self.c.post("/v1/sources/telegram/link")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["groupUrl"], "https://t.me/CuadranoBot?startgroup=abc")
        self.assertEqual(r.json()["code"], "abc"); mk.assert_called_once()
        url = crear_enlace_telegram(self.cid)
        self.assertIn("?start=", url)
        self.assertEqual(url_grupo_telegram(url), url.replace("?start=", "?startgroup=", 1))
        self.assertIsNone(url_grupo_telegram("https://t.me/bot"))

    def test_start_en_grupo_vincula_la_misma_cuenta(self):
        cod = self.codigo(); m = self.msg(doc=False)
        self.start(m, cod)
        self.assertIn("Grupo vinculado", m.reply_text.call_args.args[0])
        self.assertEqual(self.sql("SELECT cliente_id FROM telegram_chats WHERE chat_id=?", (GRUPO,))[0][0], self.cid)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_codigos")[0][0], 0)   # un solo uso

    def test_start_grupo_gratis_no_vincula(self):
        cod = self.codigo(); self.gratis(); m = self.msg(doc=False)
        self.start(m, cod)
        self.assertIn("plan Pro", m.reply_text.call_args.args[0])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM telegram_chats")[0][0], 0)

    def test_pdf_del_grupo_entra_en_la_cuenta(self):
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (GRUPO, self.cid))
        m = self.msg()
        with mock.patch.object(self.T, "ingest_file", return_value={"estado": "duplicado"}) as ing, mock.patch.object(self.T, "marcar_sync"):
            asyncio.run(self.T.recibir(SimpleNamespace(message=m), None))
        ing.assert_called_once()
        self.assertEqual(ing.call_args.args[0], self.cid)
        self.assertEqual(ing.call_args.kwargs["origen"], "telegram")

    def test_mencion_responde_sin_ia_y_el_texto_suelto_no(self):
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (GRUPO, self.cid))
        m = self.msg(doc=False, text="@CuadranoBot mira esto")
        with mock.patch.object(self.T, "ingest_file") as ing:
            asyncio.run(self.T.mencion(SimpleNamespace(message=m), None))
        ing.assert_not_called()
        self.assertIn("PDF", m.reply_text.call_args.args[0])
        suelto = self.msg(doc=False, text="quedamos a las cinco")
        asyncio.run(self.T.mencion(SimpleNamespace(message=suelto), None))
        suelto.reply_text.assert_not_called()
        self.assertFalse(self.T.menciona_al_bot(self.msg(doc=False, text="/start hola")))
        otro = self.msg(doc=False, text="@otro hola")
        self.assertFalse(self.T.menciona_al_bot(otro))

    def test_mencion_sin_vincular_y_gratis(self):
        m = self.msg(doc=False, text="@cuadranobot")
        asyncio.run(self.T.mencion(SimpleNamespace(message=m), None))
        self.assertIn("Añadir a un grupo", m.reply_text.call_args.args[0])
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (GRUPO, self.cid))
        self.gratis(); m2 = self.msg(doc=False, text="@CuadranoBot")
        asyncio.run(self.T.mencion(SimpleNamespace(message=m2), None))
        self.assertIn("plan Pro", m2.reply_text.call_args.args[0])

    def test_canal_no_se_responde(self):
        m = self.msg(tipo="channel", text="@CuadranoBot")
        asyncio.run(self.T.start(SimpleNamespace(message=m), SimpleNamespace(args=["x"])))
        asyncio.run(self.T.recibir(SimpleNamespace(message=m), None))
        asyncio.run(self.T.mencion(SimpleNamespace(message=m), None))
        m.reply_text.assert_not_called()

    def test_fuentes_dice_grupo(self):
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (GRUPO, self.cid))
        s = {x["id"]: x for x in self.c.get("/v1/sources").json()}["telegram"]
        self.assertEqual((s["active"], s["detail"]), (True, "Grupo vinculado"))
        self.sql("INSERT INTO telegram_chats (chat_id, cliente_id) VALUES (?,?)", (99, self.cid))
        s = {x["id"]: x for x in self.c.get("/v1/sources").json()}["telegram"]
        self.assertEqual(s["detail"], "Chat y grupo vinculados")
        self.gratis()
        s = {x["id"]: x for x in self.c.get("/v1/sources").json()}["telegram"]
        self.assertEqual((s["locked"], s["active"], s["detail"]), (True, False, "Disponible solo en el plan Pro"))


if __name__ == "__main__":
    unittest.main()
