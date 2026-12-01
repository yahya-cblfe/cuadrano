# facturas-app (Cuadrano)

Herramienta de contabilidad para autónomos en España. Recoge facturas de **Gmail, Google Drive y Telegram**,
extrae los datos con un **LLM local (Ollama)** y las clasifica como **ingreso / gasto / revisar**.
Detecta copias exactas, no-facturas (presupuestos, albaranes, proformas, newsletters…) y facturas rectificativas,
y guarda todo en SQLite. Una app **Streamlit** (`app.py`) muestra el panel, los modelos 303/130 y la exportación.

## Arquitectura

```
Gmail / Drive ──> integrations/google_sync ──┐
Telegram ───────> integrations/telegram_bot ─┤──> datos/sync/<cliente_id>/
                                             │
                                  core/pipeline.procesar()
                                  ├─ core/motor  (texto PDF, totales impresos, NIFs, reglas, clasificación)
                                  ├─ core/llm    (Ollama local o Gemini en Vertex AI)
                                  └─ core/db     (esquema SQLite) ──> facturas.db
                                                                        │
                                       app.py (Streamlit) + core/auth ──┘
```

## Mapa de módulos

| Ruta | Qué hace |
|---|---|
| `config.py` | Rutas del proyecto, modelos de Ollama, scopes de Google y lectura de variables de entorno |
| `core/db.py` | `connect()`, `init_db()` y `add_col()`: esquema de `clientes`, `facturas` y `telegram_chats` (solo `CREATE IF NOT EXISTS` y `ALTER ADD COLUMN` protegido) |
| `core/motor.py` | Extracción y reglas: importes impresos (base, IVA con desglose, IRPF, total, con signo), NIF/CIF/NIE (validación y normalización), detección de no-facturas y rectificativas, clasificación de ingreso o gasto, confianza |
| `core/llm.py` | Único punto de acceso al LLM (`extraer()`), con un reintento si Ollama da error |
| `core/pipeline.py` | `procesar()` de un documento y CLI de sincronización y procesado por cliente |
| `core/auth.py` | Usuarios: PBKDF2-SHA256 con 600k iteraciones (los hashes antiguos de 200k se rehacen al entrar), sal por usuario, `hmac.compare_digest`; planes free/pro/premium |
| `integrations/google_sync.py` | OAuth de Google y descarga de Drive y Gmail (nombres de fichero saneados, sin path traversal) |
| `integrations/telegram_bot.py` | Bot que solo acepta chats registrados en `telegram_chats` |
| `app.py` | Interfaz Streamlit |
| `alta.py` | Da de alta un cliente: `python alta.py "Nombre" NIF "negocio" [token.json] [chat_id]` |
| `gen_test_facturas.py`, `gen_test_hard.py` | Generan facturas ficticias de prueba en `datos/test` y `datos/test_hard` |
| `tests/` | `test_motor.py` (unitarios, sin LLM), `test_app_real.py` / `test_app_edit.py` (app Streamlit sobre una copia de la BD; helper `test_seed.py`), `score_test.py` y `reclasificar_test.py` (evaluaciones con LLM) |
| `motor.py`, `pipeline.py`, `auth.py`, `llm.py`, `google_sync.py`, `telegram_bot.py` (raíz) | Shims de compatibilidad: `import pipeline` devuelve el mismo módulo que `core.pipeline`, y `python pipeline.py …` sigue funcionando |

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Ficheros locales, que no se versionan (están en `.gitignore`):
- `credentials.json`: cliente OAuth de Google (Desktop app)
- `token*.json`: tokens OAuth, uno por cliente (columna `clientes.token_google`)
- `.env`: variables de entorno
- `facturas.db`, `datos/`

### Variables de entorno (`.env`, solo nombres)

| Variable | Uso |
|---|---|
| `TELEGRAM_TOKEN` | Token del bot de Telegram |
| `LLM_PROVIDER` | `local` (por defecto, Ollama) o `vertex` |
| `GCP_PROJECT`, `GCP_LOCATION`, `GEMINI_MODEL` | Solo con `LLM_PROVIDER=vertex` |
| `SIN_SYNC` | `1` = procesar solo los ficheros locales, sin descargar de Gmail ni Drive |
| `GOOGLE_SCAN` | `on` = escanear Gmail y Drive (programado, «Sincronizar ahora» y al conectar Google). **Apagado por defecto** porque cada escaneo cuesta (LLM); el job de Cloud Scheduler `cuadrano-sync-diario` (europe-west1, cada hora) está en pausa |
| `FACTURAS_DB` | Ruta de la BD que usa `app.py` (por defecto `facturas.db`) |
| `TEST_MAILBOX`, `TEST_CLIENTE_ID`, `PROTECTED_NIF`, `PROTECTED_NAME` | Solo para `cargar_test.py` (buzón de prueba y cliente protegido) |

### Modelos de Ollama

```powershell
ollama pull qwen2.5:14b     # texto (PDF)
ollama pull qwen2.5vl:7b    # imágenes (fotos y escaneos)
```
Se configuran en `config.py` (`MODELO_TEXTO`, `MODELO_IMAGEN`). Hace falta una GPU con unos 10 GB de VRAM o más.

## Uso

```powershell
# App web
.\.venv\Scripts\streamlit.exe run app.py

# Sincronizar y procesar un cliente (Gmail/Drive + clasificación)
.\.venv\Scripts\python.exe pipeline.py --cliente-id 1
# Solo ficheros ya descargados en datos\sync\<id>
$env:SIN_SYNC="1"; .\.venv\Scripts\python.exe pipeline.py --cliente-id 1

# Bot de Telegram (necesita TELEGRAM_TOKEN en .env)
.\.venv\Scripts\python.exe telegram_bot.py
```

## Tests

```powershell
.\.venv\Scripts\python.exe tests\test_motor.py      # unitarios, rápidos, sin LLM
.\.venv\Scripts\python.exe auth.py                  # autotest de auth en una copia temporal de la BD
.\.venv\Scripts\python.exe tests\test_app_real.py   # app Streamlit (AppTest) sobre una copia temporal de la BD
.\.venv\Scripts\python.exe tests\test_app_edit.py   # edición de facturas en la app, también sobre una copia
# Evaluación completa con el LLM (lenta, usa la GPU). Siempre trabaja sobre una BD temporal.
.\.venv\Scripts\python.exe gen_test_hard.py --cliente-id 3
$env:SIN_SYNC="1"; .\.venv\Scripts\python.exe tests\score_test.py --cliente-id 3 --dir datos/test_hard
```
Los tests de `tests/` resuelven las rutas desde la raíz del proyecto, así que se pueden lanzar desde cualquier carpeta (`tests/test_seed.py` es el helper compartido que crea la copia de la BD y el usuario de prueba). Los shims y scripts de la raíz (`pipeline.py`, `gen_test_hard.py`…) se ejecutan desde la raíz. Las evaluaciones no deben usar nunca el cliente real (id 1).

## Seguridad

- Ningún secreto va en el código: los tokens y las claves se leen de `.env` o de variables de entorno, y `credentials.json`, `token*.json`, `.env` y `*.db` están en `.gitignore`.
- Todo el SQL con datos de usuario usa parámetros `?`.
- Contraseñas: PBKDF2-SHA256 con 600 000 iteraciones, sal aleatoria por usuario y comparación en tiempo constante.
- Los nombres de los adjuntos (Gmail, Drive, Telegram) se sanean y se comprueba que la ruta quede dentro de `datos/sync/<cliente>`.
- El bot de Telegram ignora los chats que no están en `telegram_chats`.
- `cargar_test.py` solo importa mensajes al buzón de prueba (`messages.import`) y nunca envía correo.
