"""Drive: lo que el usuario borra no vuelve aunque el fichero se renombre o se vuelva a exportar (descarte por id de Drive), y
tools/purgar_plantillas.py encuentra las filas que salieron de pestañas de plantilla sin borrar nada por defecto.
Almacenamiento local en una carpeta temporal y BD temporal: nunca datos/ ni facturas.db."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
from core import storage
from integrations import google_sync as G
from tools import purgar_plantillas as PP

PLANTILLA = "FACTURA Nº ____ Fecha DD/MM/AAAA Nombre Cliente Producto 1 Producto 2 TOTAL 990,04 €"
REAL = "FACTURA A-12 Fecha 03/10/2026 NIF 12345678Z Cliente B12345674 Base 100,00 IVA 21,00 TOTAL 121,00 €"


class Base(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp())
        self.p = [mock.patch.object(config, "DATOS_DIR", self.raiz), mock.patch.object(storage, "modo", return_value="local")]
        for p in self.p: p.start()

    def tearDown(self):
        for p in self.p: p.stop()


class BorradoPorId(Base):
    def _scan(self, nombre):
        drive = mock.MagicMock()
        drive.files.return_value.list.return_value.execute.return_value = {"files": [
            {"id": "1AbC-xyz_9", "name": nombre, "mimeType": "application/pdf", "size": "2048"}]}
        def bajar(req, ruta): ruta.write_bytes(b"%PDF-1.4 hoja")
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "bajar", side_effect=bajar), \
             mock.patch.object(G, "terminada", return_value=True):
            return G.sync_drive(mock.MagicMock(), 5, "12345678Z")

    def test_borrada_no_vuelve_aunque_cambie_de_nombre(self):
        self.assertEqual(self._scan("Factura octubre.pdf"), ["Factura octubre.pdf"])
        self.assertEqual(storage.leer(G.id_drive(5, "Factura octubre.pdf")).decode(), "1AbC-xyz_9")
        self.assertEqual(storage.listar("sync/5"), ["sync/5/Factura octubre.pdf"])   # el mapa no entra en la cola del escaneo
        from api.facturas import _descartar_ficheros
        _descartar_ficheros(5, ["Factura octubre.pdf"])   # «Borrar» en la app
        self.assertEqual(self._scan("Factura octubre (copia).pdf"), [])   # mismo fichero de Drive, otro nombre: no vuelve
        self.assertEqual(storage.listar("sync/5"), [])

    def test_otro_fichero_si_entra(self):
        self._scan("a.pdf")
        from api.facturas import _descartar_ficheros
        _descartar_ficheros(5, ["a.pdf"])
        drive = mock.MagicMock()
        drive.files.return_value.list.return_value.execute.return_value = {"files": [
            {"id": "otro-id", "name": "b.pdf", "mimeType": "application/pdf", "size": "2048"}]}
        with mock.patch.object(G, "build", return_value=drive), mock.patch.object(G, "terminada", return_value=True), \
             mock.patch.object(G, "bajar", side_effect=lambda req, ruta: ruta.write_bytes(b"%PDF")):
            self.assertEqual(G.sync_drive(mock.MagicMock(), 5, "12345678Z"), ["b.pdf"])


class Purga(Base):
    def test_motivos(self):
        fila = {"numero": "A-12", "emisor_nombre": "Ana", "total": 990.04}
        self.assertEqual(PP.motivo(fila, [PLANTILLA]), "todas las páginas son plantilla")
        self.assertEqual(PP.motivo(fila, [REAL, PLANTILLA, PLANTILLA]), "el total solo aparece en una pestaña de plantilla")
        self.assertIsNone(PP.motivo({**fila, "total": 121.0}, [REAL, PLANTILLA]))   # la factura real de la pestaña 1 se queda
        self.assertIsNone(PP.motivo({**fila, "total": 121.0}, None))                 # sin documento: no se toca
        self.assertEqual(PP.motivo({**fila, "numero": "DD/MM/AAAA"}, None), "número o emisor con marcas de plantilla")

    def test_simulacion_no_borra(self):
        from core.db import connect, init_db
        db = os.path.join(tempfile.mkdtemp(), "p.db"); c = init_db(connect(db))
        c.execute("INSERT INTO clientes (id, nombre, nif) VALUES (1, 'Ana', '12345678Z')")
        for h, num in (("h1", "DD/MM/AAAA"), ("h2", "A-12")):
            c.execute("INSERT INTO facturas (hash, cliente_id, archivo, tipo, total, numero) VALUES (?,1,?, 'ingreso', 990.04, ?)", (h, h + ".pdf", num))
        c.commit()
        with mock.patch.dict(os.environ, {"FACTURAS_DB": db}), mock.patch("builtins.print"):
            self.assertEqual([f["numero"] for f in PP.candidatas(1, c)], ["DD/MM/AAAA"])
            PP.main(["--cliente-id", "1"])
        self.assertEqual(c.execute("SELECT COUNT(*) FROM facturas").fetchone()[0], 2)   # sin --aplicar no se borra nada
        c.close()


if __name__ == "__main__":
    unittest.main()
