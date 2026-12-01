"""Cada `from X import Y` de api/*.py (también los de dentro de las funciones) existe: un import roto solo salta al
llamar a la ruta (p. ej. «Escanear ahora» daba 500 por `from core import config`). Sin importar nada: no hace falta numpy."""
import ast, importlib.util, os, sys, unittest
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))


def _nombres(mod: str) -> set:
    spec = importlib.util.find_spec(mod)
    if not spec or not spec.origin or not spec.origin.endswith(".py"): return set()
    arbol = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    n = set()
    for x in ast.walk(arbol):
        if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): n.add(x.name)
        elif isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store): n.add(x.id)
        elif isinstance(x, (ast.Import, ast.ImportFrom)): n |= {(a.asname or a.name).split(".")[0] for a in x.names}
    return n


class Imports(unittest.TestCase):
    def test_api(self):
        malos = []
        for f in sorted((RAIZ / "api").glob("*.py")):
            for x in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(x, ast.ImportFrom) or x.level or not x.module: continue
                if not x.module.split(".")[0] in ("api", "core", "ui", "config"): continue
                for a in x.names:
                    if importlib.util.find_spec(x.module) is None: malos.append(f"{f.name}: {x.module}"); continue
                    if a.name not in _nombres(x.module) and importlib.util.find_spec(f"{x.module}.{a.name}") is None:
                        malos.append(f"{f.name}:{x.lineno} from {x.module} import {a.name}")
        self.assertEqual(malos, [])


if __name__ == "__main__":
    unittest.main()
