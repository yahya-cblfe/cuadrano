"""Texto del propio documento de cada factura (factura_textos), para buscar sin depender de lo que leyó la IA: si la IA
leyó mal un nombre o un número, la factura sigue saliendo al buscar lo que pone en el papel.

- PDF y hojas: la capa de texto del fichero (pdfplumber / formatos.a_texto), al guardarla (gratis, sin IA).
- Fotos y escaneos sin capa de texto: una transcripción con la IA (core.llm), no al subir (no frena la petición) sino en
  la sincronización de cada hora, unas pocas por pasada (TEXTOS_IA_POR_PASADA, 20 por defecto), contando en el
  presupuesto de IA de la cuenta.

Se guarda normalizado (mayúsculas sin tildes: texto; solo letras y cifras: compacto, para NIF y números con guiones o
puntos) y, para enseñarlo en el detalle, el original recortado. Va por cuenta (cliente_id) y se borra con la factura
(api.facturas._borrar, borrar la cuenta) y, por si acaso, huerfanos() limpia lo que se quede sin su fila."""
import os
import logging
log = logging.getLogger("textos")
from pathlib import Path

from core.consultas import compacto, normalizar

TOPE = 20000          # caracteres del original que se guardan (una factura cabe de sobra)
MAX_PAGINAS = 10      # = pipeline: los PDF más largos no son facturas
PROMPT_TRANSCRIBIR = ("Transcribe TODO el texto visible de este documento, tal cual, en orden de lectura (líneas separadas por "
                      "saltos de línea). No resumas ni corrijas nada. Devuelve JSON: {\"texto\": \"...\"}.")
SCHEMA = {"type": "OBJECT", "properties": {"texto": {"type": "STRING"}}}


def guardar(c, cid: int, rowid: int, original: str, fuente: str, campos: str = "") -> None:
    """Guarda (o reemplaza) el texto de una factura. campos: nombres y número leídos, para que también se encuentren sin tildes."""
    original = (original or "").replace(chr(0), "")[:TOPE]   # Postgres no admite el carácter nulo (algunos PDF lo traen): DataError
    junto = f"{original} {(campos or '').replace(chr(0), '')}"
    c.execute("DELETE FROM factura_textos WHERE cliente_id=? AND factura_rowid=?", (int(cid), int(rowid)))
    c.execute("INSERT INTO factura_textos (cliente_id, factura_rowid, texto, compacto, fuente, creado, original) VALUES (?,?,?,?,?,?,?)",
              (int(cid), int(rowid), normalizar(junto), compacto(junto), fuente, _ahora(), original))


def borrar(c, cid: int, rowids) -> None:
    for r in rowids:
        c.execute("DELETE FROM factura_textos WHERE cliente_id=? AND factura_rowid=?", (int(cid), int(r)))


def huerfanos(c, cid: int) -> int:
    """Quita textos cuya factura ya no existe (releída, borrada por otra vía). Devuelve cuántos."""
    n = c.execute("DELETE FROM factura_textos WHERE cliente_id=? AND factura_rowid NOT IN (SELECT rowid FROM facturas WHERE cliente_id=?)",
                  (int(cid), int(cid))).rowcount or 0
    c.commit()
    return n


def original(c, cid: int, rowid: int) -> tuple[str, str] | None:
    """(texto original, fuente: pdf | hoja | ia) de una factura, o None si aún no lo tenemos."""
    r = c.execute("SELECT original, fuente FROM factura_textos WHERE cliente_id=? AND factura_rowid=?", (int(cid), int(rowid))).fetchone()
    return (r[0] or "", r[1] or "") if r else None


def de_fichero(ruta) -> tuple[str | None, str | None]:
    """(texto, fuente) sin IA: capa de texto de un PDF (hasta 10 páginas) o el texto de una hoja / XML / documento.
    (None, None) si es una imagen o un PDF escaneado (sin capa de texto)."""
    from core import formatos
    ruta = Path(ruta)
    e = formatos.ext(ruta)
    try:
        if e == ".pdf":
            import pdfplumber
            from core.motor import texto_pagina
            with pdfplumber.open(ruta) as pdf:
                t = "\n".join(texto_pagina(p) for p in pdf.pages[:MAX_PAGINAS])
            return (t, "pdf") if len(t.strip()) >= 20 else (None, None)
        if e in formatos.TEXTO_EXT or e in formatos.XML_EXT:
            t = formatos.a_texto(ruta) if e in formatos.TEXTO_EXT else ruta.read_text(encoding="utf-8", errors="ignore")
            return (t, "hoja") if t and t.strip() else (None, None)
    except Exception:  # noqa: BLE001  (fichero raro: sin texto; la búsqueda usa los campos)
        return None, None
    return None, None


def transcribir(ruta) -> str | None:
    """Transcripción con la IA de una foto o un PDF escaneado (la primera página con texto). None si falla."""
    from core import llm
    ruta = Path(ruta)
    try:
        if ruta.suffix.lower() == ".pdf":
            from core.motor import _pdf_a_imagenes
            paginas = _pdf_a_imagenes(ruta)
            try:
                partes = [str(llm.extraer(p, PROMPT_TRANSCRIBIR, schema=SCHEMA).get("texto") or "") for p in paginas[:2]]
            finally:
                for p in paginas: p.unlink(missing_ok=True)
            t = "\n".join(x for x in partes if x)
        else:
            t = str(llm.extraer(ruta, PROMPT_TRANSCRIBIR, schema=SCHEMA).get("texto") or "")
    except Exception as e:  # noqa: BLE001
        from core.ia_limites import LimiteIA
        from core.llm import IASaturada
        if isinstance(e, (LimiteIA, IASaturada)): raise   # quien llama para la pasada (presupuesto agotado o IA saturada)
        return None
    return t if t.strip() else None


def campos_de(fila) -> str:
    """Nombres y número leídos de una fila (para que la búsqueda sin tildes también los encuentre)."""
    g = (lambda k: fila.get(k)) if isinstance(fila, dict) else (lambda k: getattr(fila, k, None))
    return " ".join(str(g(k) or "") for k in ("emisor_nombre", "receptor_nombre", "numero"))


def al_guardar(con, cid: int, rowid: int, ruta, texto_leido: str, d: dict) -> None:
    """Tras guardar una factura: su texto si sale sin IA (PDF con texto, hoja). Las fotos se transcriben luego (rellenar)."""
    try:
        t, fuente = de_fichero(ruta)
        if not t and texto_leido and len(texto_leido.strip()) >= 20: t, fuente = texto_leido, "pdf"
        if t:
            guardar(con, cid, rowid, t, fuente, campos_de(d)); con.commit()
    except Exception as e:  # noqa: BLE001  (nunca rompe el guardado de la factura)
        print("textos: no se pudo guardar el texto", type(e).__name__, str(e)[:120])


def clave_fichero(cid: int, archivo: str, anio=None, trimestre=None, tipo=None) -> list[str]:
    """Dónde puede estar el documento original de una factura (como api.facturas.fichero)."""
    out = [f"sync/{int(cid)}/{archivo}"]
    try:
        if anio and trimestre: out.append(f"archivo/{int(cid)}/{int(anio)}/T{int(trimestre)}/{tipo}/{archivo}")
    except (TypeError, ValueError):
        pass
    return out


def _saturada() -> tuple:
    from core.llm import IASaturada
    return (IASaturada,)


def rellenar(c, cid: int, max_texto: int = 100, max_ia: int | None = None) -> dict:
    """Pone texto a las facturas que aún no lo tienen (las de antes de esto y las fotos): primero sin IA (PDF, hojas) y
    hasta max_ia transcripciones con IA. Devuelve {texto, ia, sin_fichero, pendientes}. Cuenta en la IA de la cuenta."""
    from core import ia_limites, storage
    if max_ia is None: max_ia = int(os.getenv("TEXTOS_IA_POR_PASADA") or 20)
    filas = c.execute("""SELECT rowid, archivo, anio, trimestre, tipo, emisor_nombre, receptor_nombre, numero FROM facturas f
                         WHERE cliente_id=? AND NOT EXISTS (SELECT 1 FROM factura_textos x WHERE x.cliente_id=f.cliente_id
                         AND x.factura_rowid=f.rowid) ORDER BY rowid DESC""", (int(cid),)).fetchall()
    c.commit()
    res = {"texto": 0, "ia": 0, "sin_fichero": 0, "pendientes": 0}
    hechos = 0
    for rowid, archivo, anio, trim, tipo, en, rn, num in filas:
        if hechos >= max_texto + max_ia: res["pendientes"] += 1; continue
        k = next((k for k in clave_fichero(cid, archivo, anio, trim, tipo) if archivo and storage.existe(k)), None)
        if not k: res["sin_fichero"] += 1; continue
        ruta = storage.ruta_local(k)
        try:
            t, fuente = de_fichero(ruta)
            if not t:
                if res["ia"] >= max_ia: res["pendientes"] += 1; continue
                with ia_limites.para(cid):
                    t = transcribir(ruta)
                fuente = "ia"; res["ia"] += 1
            if t:
                guardar(c, cid, rowid, t, fuente, f"{en or ''} {rn or ''} {num or ''}"); c.commit()
                res["texto"] += fuente != "ia"; hechos += 1
        except (ia_limites.LimiteIA,) + _saturada():
            raise   # sin presupuesto o IA saturada: el resto, en la próxima pasada (quien llama lo registra)
        except Exception as e:  # noqa: BLE001  (un documento raro no deja sin texto a los demás de la cuenta)
            try: c.rollback()
            except Exception: pass  # noqa: BLE001
            log.warning("texto de la factura %s (cliente %s): %s", rowid, cid, type(e).__name__); res.setdefault("errores", 0); res["errores"] += 1
        finally:
            storage.soltar(k)
    return res


def _ahora() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
