"""Cableado de No detectadas: un descarte de Drive o Gmail aparece en /v1/undetected,
restaurar reingesta con forzar, el atajo del hash se salta y otra cuenta no ve la fila."""
import base64
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["DATABASE_URL"] = ""
os.environ["FACTURAS_TESTING"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from core import auth, storage
from core.db import connect, init_db
from core.no_detectadas import listar, registrar_descartado
from integrations import google_sync as G
from starlette.testclient import TestClient

PW = "contraseña123"
_LETRAS = "TRWAGMYFPDXBNJZSQVHLCKE"


def _dni(n: int) -> str:
    return f"{n:08d}{_LETRAS[n % 23]}"


class Wiring(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = str(self.tmp / "w.db")
        c = init_db(connect(self.path))
        auth.init_db(self.path)
        auth.columnas(c)
        from core import no_detectadas, recurrentes
        no_detectadas.tabla(c)
        recurrentes.tabla(c)
        c.close()
        self.env = mock.patch.dict(os.environ, {
            "FACTURAS_DB": self.path, "STORAGE": "local", "FACTURAS_TESTING": "1", "DATABASE_URL": "",
            "API_PUBLIC_URL": "https://api.cuadrano.com/v1", "API_APP_URL": "https://app.cuadrano.com",
        })
        self.env.start()
        self.datos = mock.patch.object(config, "DATOS_DIR", self.tmp / "datos")
        self.datos.start()
        self.modo = mock.patch.object(storage, "modo", return_value="local")
        self.modo.start()
        self.prep = mock.patch("core.esquema.preparar", lambda db=None: None)
        self.prep.start()
        import api.main as am
        self.a = TestClient(am.crear_app(), base_url="https://api.cuadrano.com")
        self.b = TestClient(am.crear_app(), base_url="https://api.cuadrano.com")
        self.ua = self._alta(self.a, "ana.wiring@gmail.com", _dni(11223344))
        self.ub = self._alta(self.b, "luis.wiring@gmail.com", _dni(44332211))

    def tearDown(self):
        self.prep.stop()
        self.modo.stop()
        self.datos.stop()
        self.env.stop()

    def _alta(self, client, email, nif):
        r = client.post("/v1/auth/register", json={
            "name": "Ana", "email": email, "password": PW, "acepta_terminos": True, "nif": nif})
        self.assertEqual(r.status_code, 200, r.text)
        return auth.usuario_por_email(email, db=self.path)

    def _drive_descarta(self, cid, nombre="Presupuesto.pdf", datos=b"%PDF-1.4 no-factura"):
        drive = mock.MagicMock()
        drive.files.return_value.list.return_value.execute.return_value = {"files": [
            {"id": "drv-wire-1", "name": nombre, "mimeType": "application/pdf", "size": "1200"}]}

        def bajar(req, ruta):
            ruta.write_bytes(datos)

        with mock.patch.object(G, "build", return_value=drive), \
             mock.patch.object(G, "bajar", side_effect=bajar), \
             mock.patch.object(G, "filtro", return_value=("no_parece_factura", "No parece una factura.")):
            self.assertEqual(G.sync_drive(mock.MagicMock(), cid, "12345678Z"), [])
        return datos

    def test_descarte_drive_sale_en_undetected_y_no_cruza_cuentas(self):
        cid = self.ua["cliente_id"]
        self._drive_descarta(cid)
        mio = self.a.get("/v1/undetected").json()
        self.assertEqual(len(mio), 1)
        self.assertEqual(mio[0]["source"], "drive")
        self.assertEqual(mio[0]["name"], "Presupuesto.pdf")
        self.assertEqual(mio[0]["reason"], "No parece una factura.")
        self.assertTrue(mio[0]["hasFile"])
        clave = f"sync/{cid}/.nd/{mio[0]['id']}"
        self.assertEqual(storage.leer(clave), b"%PDF-1.4 no-factura")
        self.assertNotIn(clave, storage.listar(f"sync/{cid}"))
        self.assertEqual(self.b.get("/v1/undetected").json(), [])
        self.assertEqual(self.b.delete(f"/v1/undetected/{mio[0]['id']}").status_code, 404)
        self.assertEqual(self.b.post(f"/v1/undetected/{mio[0]['id']}/restore").status_code, 404)
        self.assertTrue(storage.existe(clave))
        with mock.patch("integrations.google_sync.build") as build:
            self.assertEqual(self.a.delete(f"/v1/undetected/{mio[0]['id']}").status_code, 204)
            build.assert_not_called()
        self.assertFalse(storage.existe(clave))
        self.assertEqual(self.a.get("/v1/undetected").json(), [])

    def test_gmail_guarda_id_completo_y_nombre_del_adjunto(self):
        cid = self.ua["cliente_id"]
        msg = "0123456789abcdefMensajeCompleto"
        nombre = "Factura Marzo.pdf"
        raw = b"%PDF-1.4 gmail"
        gm = mock.MagicMock()
        gm.users.return_value.messages.return_value.list.return_value.execute.return_value = {
            "messages": [{"id": msg}]}
        gm.users.return_value.messages.return_value.get.return_value.execute.return_value = {
            "id": msg, "payload": {"parts": [{
                "filename": nombre, "body": {"attachmentId": "ATT-completo-99", "size": len(raw)}}]}}
        gm.users.return_value.messages.return_value.attachments.return_value.get.return_value.execute.return_value = {
            "data": base64.urlsafe_b64encode(raw).decode()}
        with mock.patch.object(G, "build", return_value=gm), mock.patch.object(G, "filtro", return_value=("no_parece_factura", "No parece una factura.")):
            self.assertEqual(G.sync_gmail(mock.MagicMock(), cid, "12345678Z"), [])
        filas = listar(cid, "gmail")
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]["name"], nombre)
        self.assertNotIn(msg[:8], filas[0]["name"])
        self.assertEqual(filas[0]["reason"], "No parece una factura.")
        c = connect(self.path)
        try:
            gid, adj = c.execute(
                "SELECT gmail_message_id, attachment_id FROM no_detectadas WHERE id=?", (int(filas[0]["id"]),)
            ).fetchone()
        finally:
            c.close()
        self.assertEqual(gid, msg)
        self.assertEqual(adj, "ATT-completo-99")
        self.assertEqual(self.b.get("/v1/undetected?source=gmail").json(), [])
        self.assertEqual(self.a.get("/v1/undetected?source=gmail").json()[0]["name"], nombre)

    def test_forzar_salta_el_hash_y_restaurar_reingesta(self):
        from core.pipeline import ingest_file
        cid = self.ua["cliente_id"]
        datos = self._drive_descarta(cid, "Ya.pdf", b"%PDF-1.4 misma")
        item = self.a.get("/v1/undetected").json()[0]
        h = hashlib.sha256(datos).hexdigest()
        c = connect(self.path)
        try:
            c.execute(
                "INSERT INTO facturas (hash, cliente_id, archivo, origen, tipo, file_hash) VALUES (?,?,?,?,?,?)",
                (h, cid, "Ya.pdf", "drive", "gasto", h))
            c.commit()
        finally:
            c.close()
        suelto = self.tmp / "Ya.pdf"
        suelto.write_bytes(datos)
        with mock.patch("core.pipeline.procesar") as proc:
            dup = ingest_file(cid, suelto, origen="drive", forzar=False)
            proc.assert_not_called()
        self.assertEqual(dup["estado"], "duplicado")
        with mock.patch("core.pipeline.procesar", return_value="ingreso") as proc2:
            ok = ingest_file(cid, suelto, origen="drive", forzar=True)
            self.assertTrue(proc2.called)
            self.assertEqual(proc2.call_args.kwargs.get("forzar"), True)
            self.assertEqual(proc2.call_args.kwargs.get("contar"), False)
        self.assertEqual(ok["estado"], "ok")
        visto = {}

        def procesar(ruta, con, cliente_id, *a, **k):
            visto["forzar"] = k.get("forzar")
            visto["contar"] = k.get("contar")
            visto["origen"] = k.get("origen")
            visto["bytes"] = Path(ruta).read_bytes()
            return "ingreso"

        item_id = item["id"]
        import time
        with mock.patch("core.pipeline.procesar", side_effect=procesar):
            r = self.a.post(f"/v1/undetected/{item_id}/restore")   # responde al momento; lee en segundo plano
            self.assertEqual(r.status_code, 200, r.text)
            self.assertIn(r.json()["state"], ("restoring", "done"))   # en pruebas va en el acto; en producción, en segundo plano
            for _ in range(100):
                st = self.a.get(f"/v1/undetected/{item_id}").json()
                if st["state"] != "restoring": break
                time.sleep(0.05)
        self.assertEqual(st["state"], "done", st)
        self.assertIn("revísala", st["message_es"])   # restaurada: a la bandeja de revisión
        self.assertEqual(visto["forzar"], True)
        self.assertEqual(visto["contar"], False)
        self.assertEqual(visto["origen"], "drive")
        self.assertEqual(visto["bytes"], datos)
        self.assertIn("revísala", r.json()["message_es"])
        nombres = [x["id"] for x in self.a.get("/v1/undetected").json()]
        self.assertNotIn(item_id, nombres)
        self.assertFalse(storage.existe(f"sync/{cid}/.nd/{item_id}"))

    def test_purgar_borra_los_bytes(self):
        from datetime import datetime, timedelta, timezone
        from core.no_detectadas import purgar
        cid = self.ua["cliente_id"]
        nuevo = registrar_descartado(cid, "telegram", "nota.txt", "El formato no es compatible.",
                                     "formato_no_soportado", data=b"hola")
        pasado = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        c = connect(self.path)
        try:
            c.execute("UPDATE no_detectadas SET expires_at=? WHERE id=? AND cliente_id=?", (pasado, nuevo, cid))
            c.commit()
        finally:
            c.close()
        self.assertEqual(purgar(cid), 1)
        self.assertFalse(storage.existe(f"sync/{cid}/.nd/{nuevo}"))
        self.assertEqual(listar(cid), [])


if __name__ == "__main__":
    unittest.main()
