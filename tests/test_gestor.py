"""Enlace de solo lectura para el gestor: 30 días, revocable, con registro. Sin cuenta para quien lo abre.
Datos sintéticos. El ZIP y los CSV no incluyen facturas que no cuentan."""
import io
import os
import zipfile
from datetime import datetime, timedelta, timezone

from tests.test_api import APP, Base


class Gestor(Base):
    def _enlace(self):
        r = self.c.post("/v1/me/gestor")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["active"])
        self.assertTrue(r.json()["url"].startswith(APP + "/gestor?t="))
        return r.json()["url"].split("t=", 1)[1]

    def test_enlace_libros_zip_y_registro(self):
        u = self.alta()
        self.assertFalse(self.c.get("/v1/me/gestor").json()["active"])
        self.factura(u["cliente_id"], tipo="gasto", numero="R-1", emisor_nombre="=@Viveros", emisor_nif="B12345674")
        self.factura(u["cliente_id"], tipo="ingreso", numero="E-1", hash="h2", archivo="e.pdf",
                     emisor_nombre="Ana Jardines", emisor_nif="12345678Z", receptor_nombre="Hotel Las Arenas", receptor_nif="B46000001",
                     base=200, iva=42, total=242)
        self.factura(u["cliente_id"], tipo="revisar", numero="NO-ENTRA", hash="h3", cuadra=0, archivo="x.pdf")
        token = self._enlace()
        caduca = datetime.strptime(self.c.get("/v1/me/gestor").json()["expires"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertAlmostEqual((caduca - datetime.now(timezone.utc)).days, 30, delta=1)

        anon = self.c.__class__(self.c.app, base_url="https://api.cuadrano.com")
        ver = anon.get(f"/v1/gestor/{token}?year=2026&q=3")
        self.assertEqual(ver.status_code, 200, ver.text)
        body = ver.json()
        self.assertEqual(body["business"], "Ana Jardines")
        self.assertEqual(body["books"], {"emitidas": 1, "recibidas": 1})
        self.assertEqual(body["toReview"], 1)
        self.assertEqual(next(m["result"] for m in body["models"] if m["model"] == "303"), 21.0)
        self.assertNotIn("email", body)

        csv = anon.get(f"/v1/gestor/{token}/libro?book=recibidas&year=2026&q=3").content.decode("utf-8-sig")
        self.assertIn("'=@Viveros", csv)          # no se ejecuta como fórmula
        self.assertIn("R-1", csv)
        self.assertNotIn("NO-ENTRA", csv)
        self.assertNotIn("Hotel", csv)
        emitidas = anon.get(f"/v1/gestor/{token}/libro?book=emitidas&year=2026&q=3").content.decode("utf-8-sig")
        self.assertIn("Hotel Las Arenas", emitidas)
        self.assertNotIn("NO-ENTRA", emitidas)
        self.assertEqual(anon.get(f"/v1/gestor/{token}/libro?book=otra").status_code, 400)

        z = zipfile.ZipFile(io.BytesIO(anon.get(f"/v1/gestor/{token}/zip?year=2026&q=3").content))
        self.assertEqual(set(z.namelist()), {"libro_emitidas.csv", "libro_recibidas.csv"})   # sin PDF: no hay fichero guardado
        propio = zipfile.ZipFile(io.BytesIO(self.c.get("/v1/me/gestor/zip?year=2026&q=3").content))
        self.assertIn("libro_emitidas.csv", propio.namelist())

        log = self.c.get("/v1/me/gestor").json()["log"]
        self.assertEqual([x["what"] for x in log[:3]], ["Descargó el ZIP", "Descargó un libro", "Descargó un libro"])
        self.assertTrue(any(x["what"] == "Abrió el enlace" for x in log))
        self.assertNotIn(token, str(log))

        otro = self._enlace()
        self.assertNotEqual(otro, token)
        self.assertEqual(anon.get(f"/v1/gestor/{token}?year=2026&q=3").status_code, 404)
        self.assertEqual(anon.get(f"/v1/gestor/{otro}?year=2026&q=3").status_code, 200)
        self.assertEqual(self.c.delete("/v1/me/gestor").status_code, 204)
        self.assertEqual(anon.get(f"/v1/gestor/{otro}?year=2026&q=3").status_code, 404)
        self.assertFalse(self.c.get("/v1/me/gestor").json()["active"])

    def test_caducado_y_ajeno(self):
        u = self.alta()
        token = self._enlace()
        pasado = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sql("UPDATE gestor_enlaces SET caduca=? WHERE cliente_id=?", (pasado, u["cliente_id"]))
        self.assertEqual(self.c.get(f"/v1/gestor/{token}").status_code, 404)
        est = self.c.get("/v1/me/gestor").json()
        self.assertTrue(est["expired"]); self.assertIsNone(est["url"])
        anon = self.c.__class__(self.c.app, base_url="https://api.cuadrano.com")
        self.assertEqual(anon.post("/v1/me/gestor").status_code, 401)
        self.assertEqual(anon.get("/v1/gestor/no-existe").status_code, 404)
