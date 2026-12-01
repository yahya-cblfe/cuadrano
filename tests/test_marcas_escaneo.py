"""Un escaneo cancelado, con el tiempo agotado o parado a medias NO marca Gmail/Drive como sincronizados: el pr\u00f3ximo escaneo
vuelve a cubrir lo m\u00e1s antiguo (last_sync_gmail acortar\u00eda la ventana). Un escaneo completo marca como siempre. Todo con mocks."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""
import os, sys, unittest
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from test_escaneo_responde import EscaneoBase
from test_fase_escaneo import FILES


class Marcas(EscaneoBase):
    def correr(self, drive, gmail, parar=None):
        import contextlib, core.pipeline as P
        con = P.db(); marcas = []
        with contextlib.ExitStack() as st:
            for p in (mock.patch.object(P, "memoria_alta", return_value=False), mock.patch.object(P.config, "sin_sync", return_value=False),
                      mock.patch("core.google_oauth.toca_escanear", return_value=True),
                      mock.patch.object(P, "login", return_value=SimpleNamespace(scopes=["drive"])),
                      mock.patch.object(P, "sync_drive", side_effect=drive), mock.patch.object(P, "sync_gmail", side_effect=gmail),
                      mock.patch.object(P, "marcar_sync", side_effect=lambda c, cid, f: marcas.append(f))):
                st.enter_context(p)
            P.sincronizar(con, solo=self.cid, log=lambda *a, **k: None, parar=parar)
        con.close(); return marcas

    def test_escaneo_completo_marca_drive_y_gmail(self):
        self.assertEqual(self.correr(lambda *a, **k: ["a.pdf"], lambda *a, **k: []), ["drive", "gmail"])

    def test_cancelado_no_marca_nada(self):
        estado = {"cancelado": False}
        def drive(*a, **k): estado["cancelado"] = True; return []
        marcas = self.correr(drive, lambda *a, **k: [], parar=lambda: estado["cancelado"])
        self.assertEqual(marcas, [])

    def test_cancelado_durante_gmail_no_marca_gmail(self):
        estado = {"cancelado": False}
        def gmail(*a, **k): estado["cancelado"] = True; return []
        marcas = self.correr(lambda *a, **k: [], gmail, parar=lambda: estado["cancelado"])
        self.assertEqual(marcas, ["drive"])   # Drive acab\u00f3 entero antes de cancelar; Gmail no

    def test_fase_incompleta_no_se_marca_pero_la_otra_si(self):
        from integrations import google_sync as G
        parcial = G.Nuevos(["a.pdf"]); parcial.completo = False
        marcas = self.correr(lambda *a, **k: parcial, lambda *a, **k: G.Nuevos())
        self.assertEqual(marcas, ["gmail"])

    def test_gmail_parcial_no_acorta_la_ventana_del_siguiente(self):
        import core.pipeline as P
        con = P.db()
        con.execute("UPDATE clientes SET last_sync_gmail=NULL WHERE id=?", (self.cid,)); con.commit()
        from integrations import google_sync as G
        parcial = G.Nuevos(); parcial.completo = False
        self.correr(lambda *a, **k: G.Nuevos(), lambda *a, **k: parcial)
        self.assertIsNone(con.execute("SELECT last_sync_gmail FROM clientes WHERE id=?", (self.cid,)).fetchone()[0])   # sin marca: ventana entera
        con.close()


class Fases(EscaneoBase):
    def _drive(self, **kw):
        from integrations import google_sync as G
        drive = mock.MagicMock()
        drive.files.return_value.list.side_effect = lambda **k: SimpleNamespace(execute=lambda: {"files": list(FILES)})
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta, intentos=3: ruta.write_bytes(b"%PDF")):
            return G.sync_drive(mock.MagicMock(), self.cid, "B12345674", **kw)

    def test_drive_entero_es_completo(self):
        self.assertTrue(self._drive().completo)

    def test_drive_cancelado_es_incompleto(self):
        ev = []
        n = self._drive(parar=lambda: len(ev) >= 4, avance=lambda *a: ev.append(a))
        self.assertFalse(n.completo); self.assertLess(len(n), 3)

    def test_drive_con_memoria_alta_es_incompleto(self):
        from integrations import google_sync as G
        with mock.patch.object(G.storage, "memoria_alta", return_value=True):
            self.assertFalse(self._drive().completo)

    def test_gmail_cancelado_es_incompleto_y_entero_es_completo(self):
        from integrations import google_sync as G
        gets = []
        def montar():
            gmail = mock.MagicMock()
            gmail.users.return_value.messages.return_value.list.return_value.execute.return_value = {"messages": [{"id": f"m{i}xxxxxx"} for i in range(4)]}
            def get(**k): gets.append(1); return SimpleNamespace(execute=lambda **kw: {"payload": {"parts": []}})
            gmail.users.return_value.messages.return_value.get.side_effect = get
            return gmail
        with mock.patch.object(G, "build", return_value=montar()):
            self.assertTrue(G.sync_gmail(mock.MagicMock(), self.cid, "B12345674").completo)
        gets.clear()
        with mock.patch.object(G, "build", return_value=montar()):
            self.assertFalse(G.sync_gmail(mock.MagicMock(), self.cid, "B12345674", parar=lambda: len(gets) >= 2).completo)


if __name__ == "__main__":
    unittest.main()