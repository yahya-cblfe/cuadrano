"""Salida de los tests de la app en una consola Windows que no es UTF-8 (cp1252).

Esos tests imprimen texto de la interfaz (el signo menos −, «último», el punto medio ·).
Con errors='strict' print lanza UnicodeEncodeError y unittest da el módulo por roto.
"""
import sys


def segura() -> None:
    """Si la consola no puede codificar un carácter, lo sustituye en vez de tumbar el test."""
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            try: flujo.reconfigure(errors="replace")
            except Exception: pass  # noqa: BLE001  (un StringIO de unittest no siempre se deja reconfigurar)


def out(*args) -> None:
    """print que nunca lanza UnicodeEncodeError."""
    segura()
    try:
        print(*args)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        data = (" ".join(str(a) for a in args) + "\n").encode(enc, "replace")
        buf = getattr(sys.stdout, "buffer", None)
        if buf is not None:
            buf.write(data); buf.flush()
        else:
            sys.stdout.write(data.decode("ascii", "replace"))

