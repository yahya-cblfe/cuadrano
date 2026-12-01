"""Punto único para llamadas a LLM.

LLM_PROVIDER = 'local' (por defecto, Ollama) | 'vertex' (Gemini en Vertex AI vía google-genai).
"""
import json, logging, os, tempfile
from pathlib import Path

import config
MODELO_TEXTO = config.MODELO_TEXTO
MODELO_IMAGEN = config.MODELO_IMAGEN
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".gif")

_S = {"type": "STRING", "nullable": True}
FACTURA_SCHEMA = {"type": "OBJECT", "properties": {k: _S for k in (
    "numero", "emisor_nombre", "emisor_nif", "receptor_nombre", "receptor_nif", "fecha", "base", "iva", "irpf", "recargo", "total")}}
DOC_TIPOS = ("factura", "factura_simplificada", "presupuesto", "albaran", "pedido", "nomina", "extracto", "proforma", "otro")
# first reading with the AI's vote on what the document is (config.voto_ia_no_factura, core.motor.voto_ia)
FACTURA_DOC_SCHEMA = {"type": "OBJECT", "properties": {**FACTURA_SCHEMA["properties"],
    "doc_type": {"type": "STRING", "nullable": True, "enum": list(DOC_TIPOS)}, "doc_conf": {"type": "NUMBER", "nullable": True}}}
# second reading (core.motor._verificar): same fields plus the printed VAT breakdown, one entry per rate
VERIFICA_SCHEMA = {"type": "OBJECT", "properties": {**FACTURA_SCHEMA["properties"], "desglose": {"type": "ARRAY", "nullable": True,
    "items": {"type": "OBJECT", "properties": {k: _S for k in ("tipo", "base", "cuota")}}}}}
DECISION_SCHEMA = {"type": "OBJECT", "properties": {
    "tipo": {"type": "STRING", "enum": ["ingreso", "gasto"]}, "motivo": {"type": "STRING"}},
    "required": ["tipo", "motivo"]}


class IASaturada(RuntimeError):
    """El proveedor de IA sigue saturado o limitando el ritmo (429/503) tras reintentar: el documento no se pierde, se lee
    en la próxima sincronización (core.pipeline)."""

REINTENTOS = dict(attempts=3, initial_delay=2.0, max_delay=10.0, exp_base=2, jitter=1, http_status_codes=[429, 500, 502, 503, 504])


TIMEOUT_RAPIDO_MS = (15_000, 25_000)   # modelo principal (texto, imagen): un solo intento corto; si se cuelga o está saturado,
# al de reserva al momento (antes 3 intentos x 40 s = 2 min perdidos por documento colgado, medido 2026-10-24)
TIMEOUT_MS = 40_000   # por intento. Una lectura normal tarda ~5-15 s (mediana 11 s en producción, 2026-10-23); la que se cuelga
# (504 DEADLINE_EXCEEDED del endpoint UE) no suele volver, y con 60 s y 3 intentos cada una costaba 3 minutos de escaneo.
ESPERAS_SATURADA = (15, 30)   # s: con la IA aún saturada tras los reintentos del SDK, se espera y se vuelve a probar el MISMO
# documento antes de rendirse. Antes un solo 429 paraba todo el escaneo y había que pulsar «Escanear ahora» otra vez.


def saturada(e: Exception) -> bool:
    """429 (Resource exhausted: cuota compartida de Vertex), 503 (sobrecargado) o 504 (no respondió a tiempo) que siguen tras
    los reintentos: el documento no está mal, la IA no da abasto ahora mismo."""
    return getattr(e, "code", None) in (429, 503, 504) or any(x in str(e) for x in ("RESOURCE_EXHAUSTED", "DEADLINE_EXCEEDED"))


def proveedor() -> str:
    """Proveedor LLM activo: 'local' (Ollama) o 'vertex'."""
    return config.llm_provider()


def _es_imagen(x):
    return isinstance(x, Path) or (isinstance(x, str) and len(x) < 400 and x.lower().endswith(IMG_EXT) and Path(x).is_file())


def reducir(ruta: str | Path, lado: int = 1280) -> str:
    """Copia JPEG reducida (lado máx. en px) de la imagen en un fichero temporal ÚNICO; devuelve su ruta. Quien la pide
    la borra (_local/_vertex lo hacen nada más usarla): son facturas de clientes y en Cloud Run el disco es memoria."""
    from PIL import Image
    from core.imagenes import abrir
    with abrir(ruta) as src: im = src.convert("RGB"); im.thumbnail((lado, lado))
    fd, tmp = tempfile.mkstemp(prefix="red_", suffix=".jpg"); os.close(fd)
    try:
        im.save(tmp, "JPEG", quality=85)
    except Exception:
        os.unlink(tmp); raise
    return tmp


_sin_think: dict = {}   # modelo -> admite think=False (modelos con razonamiento: qwen3.x, gemma4...); leer campos no lo necesita

def _chat_local(m, msg, opts):
    import ollama
    if _sin_think.get(m) is not False:
        try:
            r = ollama.chat(model=m, messages=[msg], format="json", options=opts, think=False)
            _sin_think[m] = True
            return r
        except (ollama.ResponseError, TypeError) as e:
            if "think" not in str(e).lower(): raise
            _sin_think[m] = False   # modelo sin modo de razonamiento: se llama sin la opción
    return ollama.chat(model=m, messages=[msg], format="json", options=opts)


def _local(contenido, imagen, modelo):
    import ollama
    msg = {"role": "user", "content": contenido}
    red = reducir(imagen) if imagen else None
    if red: msg["images"] = [red]
    opts = dict(config.OLLAMA_OPTIONS)
    m = modelo or (MODELO_IMAGEN if imagen else MODELO_TEXTO)
    try:
        try:
            r = _chat_local(m, msg, opts)
        except ollama.ResponseError as e:   # p.ej. "token repeat limit reached": reintenta una vez con penalización de repetición
            logging.getLogger("llm").warning("ollama error, reintento: %s", e)
            r = _chat_local(m, msg, {**opts, "temperature": 0.2, "repeat_penalty": 1.15})
    finally:
        if red: Path(red).unlink(missing_ok=True)
    return json.loads(r["message"]["content"]), (0, 0)   # local: sin coste


_cliente = None
_clientes: dict = {}

def _cliente_vertex(timeout_ms: int, intentos: int):
    """Cliente de Vertex por (tiempo de espera, intentos), creado una vez. 429/5xx: el SDK reintenta con espera."""
    from google import genai
    from google.genai import types
    k = (timeout_ms, intentos)
    if k not in _clientes:
        _clientes[k] = genai.Client(vertexai=True, project=config.gcp_project(), location=config.gcp_location(),
                                    http_options=types.HttpOptions(timeout=timeout_ms, retry_options=types.HttpRetryOptions(**{**REINTENTOS, "attempts": intentos})))
    return _clientes[k]
_sin_pensar: dict = {}   # modelo -> admite thinking_budget=0 (True/False); sin clave = sin probar. Por modelo: el de reserva puede no admitirlo
def _vertex(contenido, imagen, schema, modelo=None):
    try:
        from google import genai
        from google.genai import types
    except ImportError as e:
        raise RuntimeError("LLM_PROVIDER=vertex requiere 'pip install google-genai'") from e
    proyecto = config.gcp_project()
    if not proyecto: raise RuntimeError("LLM_PROVIDER=vertex requiere GCP_PROJECT")
    modelo = modelo or config.gemini_model()
    if not modelo: raise RuntimeError("LLM_PROVIDER=vertex requiere GEMINI_MODEL")
    principal = modelo == config.gemini_model()
    cliente = _cliente_vertex(TIMEOUT_RAPIDO_MS[bool(imagen)] if principal else 30_000, 1 if principal else 2)
    partes = [contenido]
    if imagen:
        red = Path(reducir(imagen))
        try: datos = red.read_bytes()
        finally: red.unlink(missing_ok=True)
        partes.append(types.Part.from_bytes(data=datos, mime_type="image/jpeg"))
    base = dict(temperature=0, response_mime_type="application/json", response_schema=schema or FACTURA_SCHEMA)
    if _sin_pensar.get(modelo) is not False:   # leer campos no necesita "razonar": esos tokens se cobran como salida (lo caro)
        try:
            cfg = types.GenerateContentConfig(**base, thinking_config=types.ThinkingConfig(thinking_budget=0))
            r = cliente.models.generate_content(model=modelo, contents=partes, config=cfg)
            _sin_pensar[modelo] = True
        except Exception as e:  # noqa: BLE001  (modelo o tipo de entrada que no admite desactivar el razonamiento: se repite sin)
            if "think" not in str(e).lower(): raise
            logging.getLogger("llm").info("%s no admite thinking_budget=0; sigo sin esa opción", modelo)
            _sin_pensar[modelo] = False
    if _sin_pensar.get(modelo) is False:
        r = cliente.models.generate_content(model=modelo, contents=partes, config=types.GenerateContentConfig(**base))
    u = getattr(r, "usage_metadata", None)
    tok_in = int(getattr(u, "prompt_token_count", 0) or 0)
    tok_out = int(getattr(u, "candidates_token_count", 0) or 0) + int(getattr(u, "thoughts_token_count", 0) or 0)   # razonamiento = salida
    return json.loads(r.text), (tok_in, tok_out)


_CUPO = None   # semáforo de llamadas a la IA a la vez en este proceso (IA_CONCURRENCIA, 6)

def _cupo():
    """Tope de llamadas simultáneas a la IA en el proceso: con varios usuarios escaneando a la vez (3 documentos cada uno)
    se reparten el cupo en vez de lanzar decenas de llamadas contra la misma cuota de Vertex y la misma memoria."""
    global _CUPO
    if _CUPO is None:
        import threading
        try: n = max(1, int(os.getenv("IA_CONCURRENCIA") or 6))
        except ValueError: n = 6
        _CUPO = threading.BoundedSemaphore(n)
    return _CUPO


def extraer(entrada: str | Path, prompt: str, schema: dict | None = None, modelo: str | None = None) -> dict:
    with _cupo():
        return _extraer(entrada, prompt, schema, modelo)


def _extraer(entrada: str | Path, prompt: str, schema: dict | None = None, modelo: str | None = None) -> dict:
    """entrada: texto (str, se concatena tras el prompt) o imagen (Path/ruta). Devuelve dict.
    schema: JSON schema (solo vertex). modelo: override del modelo local."""
    from core import ia_limites
    imagen = entrada if _es_imagen(entrada) else None
    contenido = prompt if imagen else prompt + (entrada or "")
    cid = ia_limites.cliente_actual.get()
    if cid is not None: ia_limites.comprobar(cid)   # LimiteIA si la cuenta agotó su presupuesto o el tope por hora
    if proveedor() == "vertex":
        esperas = () if os.getenv("FACTURAS_TESTING") == "1" else ESPERAS_SATURADA
        reserva = config.gemini_model_reserva()
        for i in range(len(esperas) + 1):
            try:
                res, (tok_in, tok_out) = _vertex(contenido, imagen, schema); break
            except Exception as e:
                if not saturada(e): raise
                if reserva and reserva != config.gemini_model():   # otro modelo en la UE, con su propia capacidad: sin esperar
                    try:
                        logging.getLogger("llm").warning("IA saturada (%s): pruebo con %s", getattr(e, "code", "?"), reserva)
                        res, (tok_in, tok_out) = _vertex(contenido, imagen, schema, reserva); break
                    except Exception as e2:  # noqa: BLE001
                        if not saturada(e2): raise
                        e = e2
                if i == len(esperas): raise IASaturada(str(e)[:200]) from e
                import time
                logging.getLogger("llm").warning("IA saturada (%s): espero %s s y lo vuelvo a intentar", getattr(e, "code", "?"), esperas[i])
                time.sleep(esperas[i])
    elif proveedor() == "local":
        res, (tok_in, tok_out) = _local(contenido, imagen, modelo)
    else:
        raise ValueError(f"LLM_PROVIDER desconocido: {proveedor()}")
    from core import ia_documentos
    ia_documentos.anotar_llamada(tok_in, tok_out)   # coste por documento (core.ia_documentos)
    if cid is not None: ia_limites.registrar(cid, tok_in, tok_out)
    return res
