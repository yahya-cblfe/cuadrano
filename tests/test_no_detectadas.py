"""No detectadas: motivo, bytes en .nd, aislamiento, caducidad y restaurar."""
import os as _os_env
_os_env.environ["DATABASE_URL"] = ""
_os_env.environ["FACTURAS_TESTING"] = "1"
import inspect, os, sys, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = ""
os.environ["FACTURAS_TESTING"] = "1"
import config
config.database_url = lambda: None
from core import db as cdb, storage
from core.no_detectadas import (ErrorBin, borrar, fuente_de_nombre, listar, purgar,
                                registrar_descartado, restaurar)


class NoDetectadas(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        os.environ["FACTURAS_DB"] = self.db
        self.c = cdb.init_db(cdb.connect(self.db))
        self.p = [mock.patch.object(config, "DATOS_DIR", self.raiz),
                  mock.patch.object(storage, "modo", return_value="local")]
        for p in self.p:
            p.start()

    def tearDown(self):
        self.c.close()
        for p in self.p:
            p.stop()

    def _fila(self, id_):
        return self.c.execute(
            "SELECT cliente_id, source, name, reason, reason_code, drive_id, gmail_message_id, attachment_id, "
            "restored_at FROM no_detectadas WHERE id=?", (id_,)).fetchone()

    def test_vacia_y_origen_por_nombre(self):
        self.assertEqual(listar(1), [])
        self.assertEqual(fuente_de_nombre("gmail_ab12_factura.pdf"), "gmail")
        self.assertEqual(fuente_de_nombre("tg_foto.jpg"), "telegram")
        self.assertEqual(fuente_de_nombre("telegram_abcd_foto.jpg"), "telegram")
        self.assertEqual(fuente_de_nombre("Factura octubre.pdf"), "drive")
        self.assertEqual(fuente_de_nombre("upload_dd_subida.pdf"), "upload")   # regla del NIF del titular: también las subidas
        self.assertEqual(fuente_de_nombre("imap_aa.pdf"), "email")
        self.assertEqual(fuente_de_nombre("email_aa.pdf"), "email")

    def test_motivo_filtro_y_aislamiento(self):
        full = "18cafebabe0123456789abcdef" * 2
        a = registrar_descartado(1, "gmail", "factura.pdf", "No es una factura tuya.", "no_es_tuya",
                                 gmail_message_id=full, attachment_id="ATT-completo-9988", data=b"%PDF-1")
        b = registrar_descartado(1, "drive", "hoja.pdf", "Es una plantilla sin rellenar.", "plantilla",
                                 drive_id="1AbC-xyz_9", data=b"drive")
        registrar_descartado(2, "telegram", "ajeno.jpg", "Es un duplicado de otra factura.", "duplicada", data=b"b")
        gmail_id, adj = self.c.execute(
            "SELECT gmail_message_id, attachment_id FROM no_detectadas WHERE id=?", (a,)).fetchone()
        self.assertEqual(gmail_id, full)
        self.assertGreater(len(gmail_id), 8)
        self.assertEqual(adj, "ATT-completo-9988")
        self.assertEqual(self._fila(b)[4], "plantilla")
        mios = listar(1)
        self.assertEqual({(r["name"], r["source"], r["reason"]) for r in mios}, {
            ("factura.pdf", "gmail", "No es una factura tuya."),
            ("hoja.pdf", "drive", "Es una plantilla sin rellenar."),
        })
        self.assertTrue(all(r["hasFile"] for r in mios))
        self.assertEqual([r["name"] for r in listar(1, "gmail")], ["factura.pdf"])
        self.assertEqual([r["source"] for r in listar(1, "drive")], ["drive"])
        self.assertEqual(listar(1, "telegram"), [])
        self.assertEqual([r["name"] for r in listar(2)], ["ajeno.jpg"])
        self.assertNotIn("ajeno.jpg", [r["name"] for r in listar(1)])

    def test_bytes_en_nd_y_nombre_no_escapa(self):
        nuevo = registrar_descartado(5, "telegram", "../../etc/passwd", "Tiene más de 10 páginas.", "mas_de_10_paginas",
                                     data=b"secreto")
        clave = f"sync/5/.nd/{nuevo}"
        self.assertEqual(storage.leer(clave), b"secreto")
        self.assertNotIn(clave, storage.listar("sync/5"))
        todo = storage.listar_todo("sync/5")
        self.assertEqual(todo, [clave])
        self.assertFalse((self.raiz / "etc" / "passwd").exists())

    def test_eliminar_solo_quita_la_copia_de_cuadrano(self):
        storage.guardar("sync/5/gmail_ab12_factura.pdf", b"en-sync")
        storage.marcar_descartado("sync/5/gmail_ab12_factura.pdf")
        nuevo = registrar_descartado(5, "gmail", "factura.pdf", "No parece una factura.", "no_parece_factura", data=b"bin")
        self.assertTrue(borrar(5, nuevo))
        self.assertFalse(storage.existe(f"sync/5/.nd/{nuevo}"))
        self.assertEqual(listar(5), [])
        self.assertEqual(storage.leer("sync/5/gmail_ab12_factura.pdf"), b"en-sync")
        self.assertTrue(storage.descartado("sync/5/gmail_ab12_factura.pdf"))
        self.assertFalse(borrar(5, nuevo))
        self.assertFalse(borrar(9, nuevo))

    def test_caducidad(self):
        vivo = registrar_descartado(1, "drive", "sigue.pdf", "Es anterior al periodo que revisamos.", "antigua", data=b"v")
        viejo = registrar_descartado(1, "drive", "viejo.pdf", "Ya estaba en Cuadrano (el mismo archivo).", "repetida", data=b"x")
        ajeno = registrar_descartado(2, "gmail", "otro.pdf", "Es un duplicado de otra factura.", "duplicada", data=b"y")
        pasado = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.c.execute("UPDATE no_detectadas SET expires_at=? WHERE id=?", (pasado, viejo))
        self.c.execute("UPDATE no_detectadas SET expires_at=? WHERE id=?", (pasado, ajeno))
        self.c.commit()
        self.assertEqual(purgar(1), 1)
        self.assertFalse(storage.existe(f"sync/1/.nd/{viejo}"))
        self.assertEqual([r["name"] for r in listar(1)], ["sigue.pdf"])
        self.assertTrue(storage.existe(f"sync/2/.nd/{ajeno}"))
        self.assertEqual(purgar(), 1)
        self.assertFalse(storage.existe(f"sync/2/.nd/{ajeno}"))
        self.assertEqual(listar(2), [])
        self.assertTrue(vivo)

    def test_restaurar_otra_cuenta_y_sin_copia(self):
        nuevo = registrar_descartado(1, "telegram", "foto.jpg", "No es una factura tuya.", "no_es_tuya", data=b"jpg")
        with self.assertRaises(ErrorBin) as e:
            restaurar(2, nuevo, ingerir=lambda *a: {"estado": "ok"})
        self.assertEqual(e.exception.status, 404)
        self.assertTrue(storage.existe(f"sync/1/.nd/{nuevo}"))
        sin = registrar_descartado(1, "drive", "sin.pdf", "Pesa demasiado para ser una factura.", "demasiado_grande")
        with self.assertRaises(ErrorBin) as e2:
            restaurar(1, sin, ingerir=lambda *a: {"estado": "ok"})
        self.assertEqual(e2.exception.code, "no_copy")
        self.assertEqual([r["id"] for r in listar(1) if r["name"] == "sin.pdf"], [str(sin)])

    def test_restaurar_pasa_los_bytes_y_los_borra(self):
        data = b"%PDF-1.4 factura"
        nuevo = registrar_descartado(1, "gmail", "factura.pdf", "No es una factura tuya.", "no_es_tuya",
                                     gmail_message_id="msgid-completo", data=data)
        visto = {}

        def fake(cid, path, source):
            visto["cid"] = cid
            visto["bytes"] = Path(path).read_bytes()
            visto["source"] = source
            visto["nombre"] = Path(path).name
            return {"estado": "ok", "factura_id": 42}

        r = restaurar(1, nuevo, ingerir=fake)
        self.assertEqual(visto, {"cid": 1, "bytes": data, "source": "gmail", "nombre": "factura.pdf"})
        self.assertEqual(r["invoiceId"], "42")
        self.assertIn("revísala", r["message_es"])   # restaurada: siempre a la bandeja de revisión
        self.assertEqual(listar(1), [])
        self.assertFalse(storage.existe(f"sync/1/.nd/{nuevo}"))
        self.assertIsNotNone(self._fila(nuevo)[8])

    def test_sin_forzar_no_se_pierde_la_copia(self):
        from core.pipeline import ingest_file
        self.assertIn("forzar", inspect.signature(ingest_file).parameters)
        self.assertIs(inspect.signature(ingest_file).parameters["forzar"].default, False)
        nuevo = registrar_descartado(1, "drive", "larga.pdf", "Tiene más de 10 páginas.", "mas_de_10_paginas", data=b"pdf")
        r = restaurar(1, nuevo)   # ilegible: aun así queda en Facturas por revisar, con los campos vacíos, y su documento
        self.assertIn("completa los datos", r["message_es"])
        c = cdb.connect(os.environ["FACTURAS_DB"])
        try: tipo, archivo = c.execute("SELECT tipo, archivo FROM facturas WHERE rowid=?", (int(r["invoiceId"]),)).fetchone()
        finally: c.close()
        self.assertEqual(tipo, "revisar")
        self.assertEqual(storage.leer(f"sync/1/{archivo}"), b"pdf")
        self.assertEqual(listar(1), [])

    def test_mismo_drive_no_duplica(self):
        a = registrar_descartado(1, "drive", "a.pdf", "Es una plantilla sin rellenar.", "plantilla", drive_id="DRV1", data=b"1")
        b = registrar_descartado(1, "drive", "a-renombrada.pdf", "Es una plantilla sin rellenar.", "plantilla", drive_id="DRV1")
        self.assertEqual(a, b)
        self.assertEqual(len(listar(1)), 1)

    def test_source_invalido(self):
        with self.assertRaises(ValueError):
            registrar_descartado(1, "imap", "x.pdf", "no", "descartada")


if __name__ == "__main__":
    unittest.main()
