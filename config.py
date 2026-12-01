"""Configuración central: rutas del proyecto, modelos y variables de entorno.

Los secretos NUNCA se escriben aquí: se leen de variables de entorno (o del fichero .env vía load_env()).
Las funciones getter leen el entorno en cada llamada, igual que antes de centralizarlo.
"""
import os
import sys
from pathlib import Path

# Tests (python -m unittest / FACTURAS_TESTING=1): nunca .env ni Postgres, siempre SQLite.
if os.getenv("FACTURAS_TESTING") == "1" or "unittest" in (sys.argv[0] if sys.argv else ""):
    os.environ["FACTURAS_TESTING"] = "1"

def testing() -> bool:
    return os.getenv("FACTURAS_TESTING") == "1"

# --- Rutas (siempre relativas a la raíz del proyecto) ---
ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
DB_PATH = os.getenv("FACTURAS_DB") or str(ROOT / "facturas.db")   # env FACTURAS_DB: SQLite alternativa (tests)
DATOS_DIR = ROOT / "datos"
SYNC_DIR = DATOS_DIR / "sync"
CREDENTIALS_FILE = ROOT / "credentials.json"     # OAuth client de Google (no versionado)
DEFAULT_TOKEN = "token.json"                     # token OAuth por defecto (relativo a ROOT)

# --- Ventana de facturas ---
def scan_desde():
    """Primer día que cuenta: 1 de enero del año ANTERIOR (año en curso + anterior). Cubre el T4 y los resúmenes
    anuales del año pasado (390 en enero, renta de abril a junio) y a quien se da de alta a principios de año.
    Gmail y Drive solo se buscan desde aquí y las facturas más antiguas se descartan ('antigua')."""
    from datetime import date
    return date(date.today().year - 1, 1, 1)


# --- Google ---
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/gmail.readonly"]
SOCKET_TIMEOUT = 60

# --- LLM local (Ollama) ---
MODELO_TEXTO = os.getenv("OLLAMA_MODEL_TEXT") or "qwen2.5:14b"     # env: probar otro modelo local sin tocar código
MODELO_IMAGEN = os.getenv("OLLAMA_MODEL_IMAGE") or "qwen2.5vl:7b"   # (un modelo multimodal puede ser el mismo para ambos)
OLLAMA_OPTIONS = {"temperature": 0, "num_ctx": 8192}


def load_env() -> None:
    """Carga .env (si python-dotenv está instalado) sin sobrescribir variables ya definidas."""
    if testing(): return   # tests: no cargar DATABASE_URL de .env
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ENV_FILE)


def llm_provider() -> str:
    """'local' (Ollama, por defecto) o 'vertex' (Gemini en Vertex AI). Env: LLM_PROVIDER."""
    return (os.getenv("LLM_PROVIDER") or "local").strip().lower()

def gcp_project():
    """Env: GCP_PROJECT (solo LLM_PROVIDER=vertex)."""
    return os.getenv("GCP_PROJECT")

def gcp_location() -> str:
    """Env: GCP_LOCATION (por defecto 'eu': endpoint multi-región UE, aiplatform.eu.rep.googleapis.com).
    gemini-3.8-flash no está en regiones sueltas (p.ej. europe-southwest1), solo global / us / eu."""
    return os.getenv("GCP_LOCATION") or "eu"

def gemini_model() -> str:
    """Env: GEMINI_MODEL (por defecto gemini-3.8-flash, GA; verificado en la doc de Vertex AI 2026-10-16)."""
    return os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"

def gemini_model_reserva() -> str | None:
    """Env: GEMINI_MODEL_RESERVA (por defecto gemini-3.5-flash, responde en el endpoint UE: comprobado 2026-10-24). Se usa
    cuando el principal está saturado (429/503/504). 'off' lo desactiva."""
    v = os.getenv("GEMINI_MODEL_RESERVA") or "gemini-3.5-flash"
    return None if v.lower() in ("off", "no", "0") else v

def database_url():
    """Env: DATABASE_URL (postgres://... o postgresql://...). None -> SQLite local (facturas.db)."""
    if testing(): return None   # tests: nunca Postgres aunque DATABASE_URL exista
    u = (os.getenv("DATABASE_URL") or "").strip()
    return u if u.startswith(("postgres://", "postgresql://")) else None

def telegram_mode() -> str:
    """Env: TELEGRAM_MODE = 'polling' (por defecto, dev) | 'webhook' (Cloud Run)."""
    return (os.getenv("TELEGRAM_MODE") or "polling").strip().lower()

def telegram_webhook_url():
    """Env: TELEGRAM_WEBHOOK_URL (URL pública del servicio, sin la ruta /telegram)."""
    return os.getenv("TELEGRAM_WEBHOOK_URL")

def telegram_webhook_secret():
    """Env: TELEGRAM_WEBHOOK_SECRET (cabecera X-Telegram-Bot-Api-Secret-Token)."""
    return os.getenv("TELEGRAM_WEBHOOK_SECRET")

def storage_mode() -> str:
    """Env: STORAGE = 'local' (por defecto, datos/ en disco) | 'gcs' (bucket GCS_BUCKET)."""
    return (os.getenv("STORAGE") or "local").strip().lower()

def gcs_bucket():
    """Env: GCS_BUCKET (solo STORAGE=gcs)."""
    return os.getenv("GCS_BUCKET")

def google_auth_mode() -> str:
    """Env: GOOGLE_AUTH_MODE = 'desktop' (por defecto, credentials.json + token*.json) | 'web' (Cloud Run)."""
    return (os.getenv("GOOGLE_AUTH_MODE") or "desktop").strip().lower()

def oauth_redirect_uri():
    """Env: OAUTH_REDIRECT_URI (p.ej. https://<servicio-web>/ ; debe estar registrada en el cliente OAuth)."""
    return os.getenv("OAUTH_REDIRECT_URI")

def google_oauth_client():
    """Config del cliente OAuth web: env GOOGLE_OAUTH_CLIENT_JSON (contenido) o GOOGLE_OAUTH_CLIENT_FILE (ruta)."""
    import json
    raw = os.getenv("GOOGLE_OAUTH_CLIENT_JSON")
    if not raw and os.getenv("GOOGLE_OAUTH_CLIENT_FILE"):
        raw = Path(os.getenv("GOOGLE_OAUTH_CLIENT_FILE")).read_text(encoding="utf-8")
    return json.loads(raw) if raw else None

def google_login_client():
    """Cliente OAuth SOLO para «Iniciar sesión con Google» (openid email profile): env GOOGLE_LOGIN_CLIENT_JSON (secreto
    google-login-client) o GOOGLE_LOGIN_CLIENT_FILE. Sin él, el login usa el de Gmail/Drive (google_oauth_client)."""
    import json
    raw = os.getenv("GOOGLE_LOGIN_CLIENT_JSON")
    if not raw and os.getenv("GOOGLE_LOGIN_CLIENT_FILE"):
        raw = Path(os.getenv("GOOGLE_LOGIN_CLIENT_FILE")).read_text(encoding="utf-8")
    return json.loads(raw) if raw else None

def token_enc_key():
    """Env: TOKEN_ENC_KEY (clave Fernet para cifrar los tokens de Google en la BD)."""
    return os.getenv("TOKEN_ENC_KEY")

def sync_secret():
    """Env: SYNC_SECRET (cabecera X-Sync-Secret del endpoint /sync de Cloud Scheduler)."""
    return os.getenv("SYNC_SECRET")

def telegram_token():
    """Env: TELEGRAM_TOKEN (bot de Telegram)."""
    return os.getenv("TELEGRAM_TOKEN")

def google_sync_enabled() -> bool:
    """Env: GOOGLE_SYNC_ENABLED. Interruptor general de Gmail/Drive: scopes, OAuth, pantallas y escaneo. ENCENDIDO por
    defecto y limitado a google_sync_limit() plazas (se ocupan al conectar, no al darse de alta); con off/0/false no se pide ningún scope de Google en
    ningún sitio, la interfaz de Google se oculta y el escaneo se salta Gmail/Drive. El reenvío por email no depende de esto."""
    return (os.getenv("GOOGLE_SYNC_ENABLED") or "on").strip().lower() in ("1", "on", "true", "si", "sí")

def google_scopes() -> list:
    """Scopes de Gmail/Drive que se piden a Google: ninguno con GOOGLE_SYNC_ENABLED apagado."""
    return list(GOOGLE_SCOPES) if google_sync_enabled() else []

def google_sync_limit() -> int:
    """Env: GOOGLE_SYNC_LIMIT (por defecto 100): tope de permisos de Gmail/Drive de la app de Google sin verificar.
    La plaza se anota en plazas_google la primera vez que la cuenta conecta Google y no vuelve (ni al desconectar ni al
    borrar la cuenta). No es el cupo de precio fundador (early_bird_limit / billing.plazas_restantes)."""
    return int(os.getenv("GOOGLE_SYNC_LIMIT") or 100)

def escaneo_google() -> bool:
    """Env: GOOGLE_SCAN=on activa el escaneo de Gmail y Drive (Cloud Scheduler, 'Sincronizar ahora' y el primero al
    conectar Google). APAGADO por defecto: cada escaneo manda adjuntos al LLM y cuesta dinero (piloto, oct 2026).
    Nunca escanea con GOOGLE_SYNC_ENABLED apagado."""
    return google_sync_enabled() and (os.getenv("GOOGLE_SCAN") or "").strip().lower() in ("1", "on", "true", "si", "sí")

def voto_ia_no_factura() -> str:
    """Env: VOTO_IA_NO_FACTURA = off (por defecto) | log | on. La IA dice en la misma lectura qué es el documento
    (doc_type: factura, presupuesto, albarán...) y ese voto se combina con las reglas de 'No son facturas'
    (core.motor.voto_no_factura). 'log' solo lo anota (logger 'pipeline') sin cambiar ninguna decisión; 'on' lo aplica.
    'off' deja el prompt y el schema como antes."""
    v = (os.getenv("VOTO_IA_NO_FACTURA") or "").strip().lower()
    return "on" if v in ("1", "on", "true", "si", "sí") else "log" if v == "log" else "off"

def sin_sync() -> bool:
    """Env: SIN_SYNC=1 -> pipeline procesa solo ficheros locales, sin Gmail/Drive."""
    return bool(os.getenv("SIN_SYNC"))


def app_url():
    """Env: APP_URL (URL publica de la web, sin barra final). Fallback a localhost solo en local (fuera de Cloud Run)."""
    url = os.getenv("APP_URL")
    if url: return url.rstrip("/")
    return None if os.getenv("K_SERVICE") else "http://localhost:8501"


# --- Stripe (IDs de precio de TEST, no son secretos; precios con IVA incluido) ---
def stripe_prices() -> dict:
    """Env: STRIPE_PRICE_{PRO,EARLY}_{MONTH,YEAR}. Pro 12/120 EUR, early bird 9/90 EUR."""
    return {
        "pro_month": os.getenv("STRIPE_PRICE_PRO_MONTH") or "price_PLACEHOLDER_pro_month",
        "pro_year": os.getenv("STRIPE_PRICE_PRO_YEAR") or "price_PLACEHOLDER_pro_year",
        "early_month": os.getenv("STRIPE_PRICE_EARLY_MONTH") or "price_PLACEHOLDER_early_month",
        "early_year": os.getenv("STRIPE_PRICE_EARLY_YEAR") or "price_PLACEHOLDER_early_year",
    }

def early_bird_limit() -> int:
    """Env: EARLY_BIRD_LIMIT (por defecto 100)."""
    return int(os.getenv("EARLY_BIRD_LIMIT") or 100)

def stripe_secret_key():
    """Env: STRIPE_SECRET_KEY (secreto)."""
    return os.getenv("STRIPE_SECRET_KEY")

def stripe_webhook_secret():
    """Env: STRIPE_WEBHOOK_SECRET (secreto whsec_..., firma del endpoint /stripe/webhook)."""
    return os.getenv("STRIPE_WEBHOOK_SECRET")


def telegram_bot_username() -> str:
    """Usuario del bot (sin @) para el enlace t.me/<bot>?start=<código>."""
    return os.getenv("TELEGRAM_BOT_USERNAME", "").lstrip("@")



def google_login_enabled() -> bool:
    """Env: GOOGLE_LOGIN_ENABLED (por defecto on). «Iniciar sesión con Google» (solo openid, email y profile, con el mismo
    cliente OAuth web y la misma OAUTH_REDIRECT_URI). Independiente de GOOGLE_SYNC_ENABLED: no da acceso a Gmail ni a Drive."""
    return (os.getenv("GOOGLE_LOGIN_ENABLED") or "on").strip().lower() in ("1", "on", "true", "si", "sí")

def api_public_url() -> str:
    """Env: API_PUBLIC_URL (por defecto https://api.cuadrano.com/v1): base pública de la API v1 (para las URIs de vuelta de
    Google y las URLs de los ficheros). Sus /auth/google/callback y /sources/google/callback deben estar en el cliente OAuth."""
    return (os.getenv("API_PUBLIC_URL") or "https://api.cuadrano.com/v1").strip().rstrip("/")

def api_app_url() -> str:
    """Env: API_APP_URL: la app nueva (redesign) a la que vuelve la API; por defecto APP_URL o https://app.cuadrano.com."""
    return (os.getenv("API_APP_URL") or os.getenv("APP_URL") or "https://app.cuadrano.com").strip().rstrip("/")

def api_origins() -> list[str]:
    """Env: API_ORIGINS (separados por comas): orígenes con CORS y credenciales. Por defecto la app y la web."""
    raw = os.getenv("API_ORIGINS") or f"{api_app_url()},https://cuadrano.com,https://www.cuadrano.com"
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]

def api_proxy_secret() -> str:
    """Env: API_PROXY_SECRET (Secret Manager). Con él, la API solo atiende lo que llega por cuadrano-proxy (Cloudflare), que
    añade la cabecera X-Cuadrano-Proxy con el mismo valor: la URL pública *.run.app responde 403 al resto. Vacío = sin
    comprobar (local y tests)."""
    return (os.getenv("API_PROXY_SECRET") or "").strip()

def api_cookie_domain() -> str | None:
    """Env: API_COOKIE_DOMAIN (por defecto .cuadrano.com, para app. y api.); vacío = solo el host de la API (local)."""
    v = os.getenv("API_COOKIE_DOMAIN")
    return ".cuadrano.com" if v is None else (v.strip() or None)

def ms_oauth_enabled() -> bool:
    """Env: MS_OAUTH_ENABLED (por defecto APAGADO). «Conectar con Microsoft» (Graph, Mail.Read): con él apagado no se
    ofrece, no se aceptan vueltas de Microsoft ni se escanean cuentas de ese tipo, y no hace falta ninguna config de Azure.
    Outlook, Hotmail y Live se conectan por IMAP (outlook.office365.com:993) con una contraseña de aplicación."""
    return (os.getenv("MS_OAUTH_ENABLED") or "off").strip().lower() in ("1", "on", "true", "si", "sí")

def ms_client_id() -> str:
    """Env: MS_CLIENT_ID. Aplicación de Microsoft Entra (cuentas personales y de trabajo) para «Conectar con Microsoft»
    (Outlook/Hotmail por Microsoft Graph, permiso Mail.Read de solo lectura). Vacío: la opción no se ofrece."""
    return (os.getenv("MS_CLIENT_ID") or "").strip()

def ms_client_secret() -> str:
    """Env: MS_CLIENT_SECRET (secreto de la aplicación de Microsoft Entra; Secret Manager)."""
    return (os.getenv("MS_CLIENT_SECRET") or "").strip()

def ms_redirect_uri() -> str:
    """Env: MS_REDIRECT_URI; por defecto la misma que Google (OAUTH_REDIRECT_URI, p.ej. https://app.cuadrano.com/).
    Debe estar registrada tal cual (plataforma Web) en la aplicación de Microsoft Entra."""
    return (os.getenv("MS_REDIRECT_URI") or os.getenv("OAUTH_REDIRECT_URI") or "").strip()

def inbound_email_secret() -> str:
    """Secreto compartido con el Worker de Cloudflare (cabecera X-Inbound-Secret)."""
    return os.getenv("INBOUND_EMAIL_SECRET", "")


TERMINOS_VERSION = "2026-10-22"   # versión de Términos y Política de privacidad que acepta quien se da de alta
