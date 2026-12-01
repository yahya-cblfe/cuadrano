"""Review counter (one shared function, scoped to client+quarter) and monthly Ingresos/Gastos/Resultado."""
import os as _os_env; _os_env.environ["DATABASE_URL"] = ""   # tests: nunca Postgres (load_env no lo rellena)
import os, sys, unittest
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from core import datos as data


def _df():
    rows = [  # cliente_id, anio, trimestre, tipo, cuadra, revisada, lowconf, fecha, base
        (1, 2026, 3, "revisar", True, False, False, "2026-08-02", 50),
        (1, 2026, 3, "gasto", False, False, False, "2026-08-03", 40),   # doesn't add up -> pending
        (1, 2026, 2, "revisar", True, False, False, "2026-05-01", 10),  # other quarter
        (1, 2026, 3, "ingreso", True, False, False, "2026-08-04", 1000),
        (1, 2026, 3, "gasto", True, True, False, "2026-08-05", 300),
        (1, 2026, 3, "ingreso", True, False, False, "2026-07-30", 999),  # other month
        (2, 2026, 3, "revisar", True, False, False, "2026-08-06", 5),   # other client
        (1, 2026, 3, "descartar", False, False, False, "2026-08-07", 7),
    ]
    return pd.DataFrame(rows, columns=["cliente_id", "anio", "trimestre", "tipo", "cuadra", "revisada", "lowconf", "fecha", "base"])


class T(unittest.TestCase):
    def test_review_count(self):
        t = _df()
        self.assertEqual(data.review_count(t, 1, 2026, 3), 2)
        self.assertEqual(data.review_count(t, 1, 2026, 2), 1)
        self.assertEqual(data.review_count(t, 2, 2026, 3), 1)
        ctx = data.Ctx(cid=1, cli=("x", ""), t=t[t.cliente_id == 1], plan="free", anio=2026, trim=3)
        self.assertEqual(len(ctx.pend), data.review_count(t, 1, 2026, 3))  # inbox list == counter

    def test_month_totals(self):
        m = data.month_totals(_df()[lambda d: d.cliente_id == 1], date(2026, 8, 20))
        self.assertEqual(m["ingresos"], 1000.0)
        self.assertEqual(m["gastos"], 340.0)
        self.assertEqual(m["resultado"], 660.0)


if __name__ == "__main__":
    unittest.main()
