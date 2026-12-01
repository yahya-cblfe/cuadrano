"""Compatibilidad: el código vive en integrations.telegram_bot. `import telegram_bot` y `python telegram_bot.py ...` siguen funcionando."""
import runpy as _runpy, sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
if __name__ == "__main__":
    _runpy.run_module("integrations.telegram_bot", run_name="__main__", alter_sys=True)
else:
    import integrations.telegram_bot as _m
    _sys.modules[__name__] = _m   # mismo objeto módulo: monkeypatches y globals compartidos
