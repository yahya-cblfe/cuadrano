"""Pista de deducible / 50 % / no deducible: reglas en una tabla (no la IA), override del usuario.
No cambia el 303. Datos sintéticos."""
import os
from unittest import mock

from core.db import connect
from core.deducible import AVISO, sembrar
from tests.test_api import Base


class Deducible(Base):
    def _ded(self, rid):
        r = self.c.get(f"/v1/invoices/{rid}")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["deductible"]

    def test_regla_override_y_el_303_no_cambia(self):
        u = self.alta()
        rid = self.factura(u["cliente_id"], emisor_nombre="Repsol Estación 4412")
        d = self._ded(rid)
        self.assertEqual(d["level"], "50")
        self.assertEqual(d["category"], "Combustible")
        self.assertEqual(d["rule"], "50")
        self.assertFalse(d["override"])
        self.assertEqual(d["note"], AVISO)
        self.assertIn("50", d["reason"])
        en_lista = self.c.get("/v1/invoices").json()["items"]
        self.assertEqual(en_lista[0]["deductible"]["level"], "50")

        imp = lambda: next(m["result"] for m in self.c.get("/v1/taxes?year=2026&q=3").json() if m["model"] == "303")  # noqa: E731
        antes = imp()
        r = self.c.post(f"/v1/invoices/{rid}/deducible", json={"level": "no"})
        self.assertEqual(r.status_code, 200, r.text)
        d = r.json()["deductible"]
        self.assertEqual((d["level"], d["override"], d["rule"], d["reason"]), ("no", True, "50", "Lo has marcado tú."))
        self.assertEqual(d["note"], AVISO)
        self.assertEqual(imp(), antes)   # marcarlo no cambia el modelo
        self.assertEqual(antes, -21.0)   # el IVA del gasto sigue contando entero
        d = self.c.post(f"/v1/invoices/{rid}/deducible", json={"level": None}).json()["deductible"]
        self.assertEqual((d["level"], d["override"]), ("50", False))
        self.assertEqual(self.c.post(f"/v1/invoices/{rid}/deducible", json={}).status_code, 400)

        cafe = self.factura(u["cliente_id"], emisor_nombre="Cafetería del Puerto", hash="hcafe")
        self.assertEqual(self._ded(cafe)["level"], "no")
        self.assertEqual(self._ded(cafe)["category"], "Restauración")
        bar = self.factura(u["cliente_id"], emisor_nombre="Barbara Estudio", hash="hbar")
        self.assertIsNone(self._ded(bar)["level"])   # «bar» no está dentro de Barbara
        self.assertEqual(self._ded(bar)["note"], AVISO)
        ing = self.factura(u["cliente_id"], tipo="ingreso", emisor_nombre="Repsol", hash="hing")
        self.assertIsNone(self._ded(ing))
        self.assertEqual(self.c.post(f"/v1/invoices/{ing}/deducible", json={"level": "no"}).status_code, 400)

        self.c.cookies.clear()
        self.alta(email="otro@gmail.com", nif=None)
        self.assertEqual(self.c.post(f"/v1/invoices/{rid}/deducible", json={"level": "deducible"}).status_code, 404)

    def test_la_tabla_se_edita_sin_pisar_ni_desplegar(self):
        u = self.alta()
        self.assertEqual(self.c.put("/v1/admin/deducible", json={"categoria": "Poda", "nivel": "deducible", "motivo": "Trabajo de la actividad.", "palabras": "poda"}).status_code, 403)
        with mock.patch.dict(os.environ, {"ADMIN_EMAILS": "ana@gmail.com"}):
            r = self.c.put("/v1/admin/deducible", json={"categoria": "Poda", "nivel": "deducible", "motivo": "Trabajo de la actividad.", "palabras": "poda", "orden": 5})
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.c.put("/v1/admin/deducible", json={"categoria": "Poda", "nivel": "quizas", "motivo": "x", "palabras": "poda"}).status_code, 400)
        rid = self.factura(u["cliente_id"], emisor_nombre="Poda Norte")
        self.assertEqual(self._ded(rid)["category"], "Poda")
        self.assertEqual(self._ded(rid)["reason"], "Trabajo de la actividad.")
        self.sql("UPDATE deducible_reglas SET nivel='no', motivo='Ahora no.' WHERE categoria='Poda'")
        self.assertEqual((self._ded(rid)["level"], self._ded(rid)["reason"]), ("no", "Ahora no."))
        self.sql("UPDATE deducible_reglas SET motivo='editado' WHERE categoria='Combustible'")
        c = connect(self.path)
        try: sembrar(c); sembrar(c); c.commit()
        finally: c.close()
        self.assertEqual(self.sql("SELECT motivo FROM deducible_reglas WHERE categoria='Combustible'")[0][0], "editado")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM deducible_reglas WHERE categoria='Combustible'")[0][0], 1)
        self.sql("UPDATE deducible_reglas SET activa=0 WHERE categoria='Poda'")
        self.assertIsNone(self._ded(rid)["level"])
