"""Almacenamiento de ficheros de facturas (lo que antes vivía directamente en datos/).

STORAGE=local (por defecto): datos/<clave> en disco, exactamente como siempre.
STORAGE=gcs: objetos <clave> en el bucket GCS_BUCKET (google-cloud-storage, import perezoso),
             con una caché local en el directorio temporal para procesar (pdfplumber/PIL necesitan ruta).

Las claves son rutas relativas con '/', p.ej. 'sync/3/gmail_ab12_factura.pdf' o 'archivo/3/2026/T1/gasto/x.pdf'.
"""
import shutil
import tempfile
from pathlib import Path

import config

_bucket = None


def modo() -> str:
    return config.storage_mode()


def _clave(clave: str) -> str:
    c = str(clave).replace("\\", "/").strip("/")
    if not c or any(p in ("", ".", "..") for p in c.split("/")):
        raise ValueError(f"clave de almacenamiento inválida: {clave!r}")
    return c


def _raiz() -> Path:
    """Raíz local: datos/ (local) o caché temporal (gcs)."""
    if modo() == "gcs":
        return Path(tempfile.gettempdir()) / "cuadrano_cache"
    return config.DATOS_DIR


def _gcs():
    global _bucket
    if _bucket is None:
        from google.cloud import storage as gcs   # perezoso: solo hace falta con STORAGE=gcs
        nombre = config.gcs_bucket()
        if not nombre: raise RuntimeError("STORAGE=gcs requiere GCS_BUCKET")
        _bucket = gcs.Client().bucket(nombre)
    return _bucket


def ruta_local(clave: str, descargar: bool = True) -> Path:
    """Ruta en disco para la clave (crea la carpeta). En gcs la descarga a la caché si existe y descargar=True."""
    p = _raiz() / _clave(clave)
    p.parent.mkdir(parents=True, exist_ok=True)
    if modo() == "gcs" and descargar and not p.exists():
        b = _gcs().blob(_clave(clave))
        if b.exists(): b.download_to_filename(str(p))
    return p


def subir(clave: str) -> None:
    """Confirma el fichero escrito en ruta_local(clave, descargar=False). No-op en local."""
    if modo() == "gcs":
        _gcs().blob(_clave(clave)).upload_from_filename(str(_raiz() / _clave(clave)))


def guardar(clave: str, datos: bytes) -> Path:
    p = ruta_local(clave, descargar=False)
    p.write_bytes(datos); subir(clave)
    return p


def guardar_fichero(clave: str, origen: Path) -> Path:
    """Copia un fichero local existente a la clave."""
    p = ruta_local(clave, descargar=False)
    if Path(origen).resolve() != p.resolve(): shutil.copy2(origen, p)
    subir(clave)
    return p


def leer(clave: str) -> bytes:
    if modo() == "gcs": return _gcs().blob(_clave(clave)).download_as_bytes()
    return (_raiz() / _clave(clave)).read_bytes()


def existe(clave: str) -> bool:
    if modo() == "gcs": return _gcs().blob(_clave(clave)).exists()
    return (_raiz() / _clave(clave)).exists()


def borrar(clave: str) -> None:
    p = _raiz() / _clave(clave)
    if p.exists(): p.unlink()
    if modo() == "gcs":
        b = _gcs().blob(_clave(clave))
        if b.exists(): b.delete()


def memoria_mb() -> float | None:
    """Memoria aproximada de este proceso en MB: RSS + ficheros de la caché local (en Cloud Run el disco es memoria).
    None si no se puede medir (fuera de Linux)."""
    import os
    try:
        with open("/proc/self/status") as f:
            rss = next(int(l.split()[1]) for l in f if l.startswith("VmRSS:")) / 1024
    except (OSError, StopIteration, ValueError):
        return None
    cache = 0
    for r_, _, fs in os.walk(_raiz()):
        for n in fs:
            try: cache += os.path.getsize(os.path.join(r_, n))
            except OSError: pass
    return rss + cache / 1048576


def memoria_alta() -> bool:
    """Por encima de SYNC_MEM_MAX_MB (por defecto 800 de los 1024 MB de cuadrano-sync) hay que parar antes de que
    Cloud Run mate la instancia; lo que quede se hace en la siguiente ejecución."""
    import os
    m = memoria_mb()
    return m is not None and m > float(os.getenv("SYNC_MEM_MAX_MB") or 800)


def soltar(clave: str) -> None:
    """gcs: borra la copia local en caché (en Cloud Run el disco es memoria). No-op en local."""
    if modo() == "gcs": (_raiz() / _clave(clave)).unlink(missing_ok=True)


def _marca(clave: str) -> str:
    d, n = _clave(clave).rsplit("/", 1)
    return f"{d}/.descartados/{n}"


def marcar_descartado(clave: str) -> None:
    """Recuerda que esta clave no era una factura (marca vacía en <carpeta>/.descartados/, fuera de listar())."""
    guardar(_marca(clave), b""); soltar(_marca(clave))


def descartado(clave: str) -> bool:
    return existe(_marca(clave))


def borrar_prefijo(prefijo: str) -> int:
    """Borra TODO bajo el prefijo (subcarpetas incluidas), en el bucket y en la caché/disco. Devuelve cuántos objetos."""
    pre = _clave(prefijo) + "/"
    n = 0
    if modo() == "gcs":
        for b in list(_gcs().list_blobs(prefix=pre)):
            b.delete(); n += 1
    d = _raiz() / _clave(prefijo)
    if d.exists():
        n += sum(1 for f in d.rglob("*") if f.is_file()) if modo() != "gcs" else 0
        shutil.rmtree(d, ignore_errors=True)
    return n


def listar_todo(prefijo: str) -> list[str]:
    """Todas las claves bajo el prefijo, subcarpetas incluidas (exportación de datos)."""
    pre = _clave(prefijo) + "/"
    if modo() == "gcs":
        return sorted(b.name for b in _gcs().list_blobs(prefix=pre) if not b.name.endswith("/"))
    d = _raiz() / _clave(prefijo)
    return sorted(pre + f.relative_to(d).as_posix() for f in d.rglob("*") if f.is_file()) if d.exists() else []


def listar(prefijo: str) -> list[str]:
    """Claves bajo el prefijo (carpeta), ordenadas, sin subcarpetas."""
    pre = _clave(prefijo) + "/"
    if modo() == "gcs":
        return sorted(b.name for b in _gcs().list_blobs(prefix=pre, delimiter="/") if not b.name.endswith("/"))
    d = _raiz() / pre
    return sorted(pre + f.name for f in d.glob("*") if f.is_file()) if d.exists() else []
