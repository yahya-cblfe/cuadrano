# Despliegue de Cuadrano (facturas-app) en Google Cloud Run — europe-southwest1 (Madrid)

Dos servicios Cloud Run desde **una sola imagen**:
- `cuadrano-web`: Streamlit (`app.py`) en `$PORT`.
- `cuadrano-bot`: bot de Telegram en modo webhook (`python -m integrations.telegram_bot`, `TELEGRAM_MODE=webhook`).
- `cuadrano-sync`: endpoint `POST /sync` para Cloud Scheduler (`python -m integrations.sync_server`), protegido con `X-Sync-Secret`.

BD: Postgres en Neon (EU, Frankfurt) vía `DATABASE_URL`. LLM: Gemini en Vertex AI (`LLM_PROVIDER=vertex`).
En local nada cambia: sin `DATABASE_URL` se usa `facturas.db`; sin `TELEGRAM_MODE` el bot hace polling; `LLM_PROVIDER` por defecto `local` (Ollama).

## Variables de entorno
| Variable | Servicio | Valor |
|---|---|---|
| `DATABASE_URL` | web, bot | secreto, `postgresql://...?sslmode=require` |
| `LLM_PROVIDER` | web, bot | `vertex` |
| `GCP_PROJECT` | web, bot | id del proyecto |
| `GCP_LOCATION` | web, bot, sync | `eu` (por defecto; multi-región UE, procesamiento dentro de la UE). `gemini-3.8-flash` solo está en `global`, `us` y `eu`, no en `europe-southwest1` |
| `GEMINI_MODEL` | web, bot, sync | por defecto `gemini-3.8-flash` (GA) |
| `TELEGRAM_TOKEN` | bot | secreto |
| `TELEGRAM_MODE` | bot | `webhook` |
| `TELEGRAM_WEBHOOK_URL` | bot | `https://<url-de-cuadrano-bot>` (sin barra final; la ruta es `/telegram`) |
| `TELEGRAM_WEBHOOK_SECRET` | bot | secreto aleatorio; Telegram lo envía en `X-Telegram-Bot-Api-Secret-Token` y PTB rechaza peticiones sin él |
| `STORAGE` | web, bot, sync | `gcs` (por defecto `local` = `datos/` en disco) |
| `GCS_BUCKET` | web, bot, sync | nombre del bucket (sin `gs://`) |
| `GOOGLE_AUTH_MODE` | web, sync | `web` (por defecto `desktop` = credentials.json + token*.json, solo dev) |
| `GOOGLE_SYNC_ENABLED` | web, sync | `on` por defecto. Interruptor general de Gmail/Drive: con `off` no se pide ningún scope de Google, se ocultan «Conectar Google» y «Conectado como», el login OAuth se rechaza y el escaneo se salta Google. El reenvío por email, Telegram y las subidas siguen igual |
| `GOOGLE_SYNC_LIMIT` | web, sync | `100` por defecto: solo las primeras N cuentas (por orden de alta, sin la demo) pueden conectar Gmail/Drive; las demás usan el reenvío. Una cuenta ya conectada no pierde el acceso |
| `GOOGLE_SCAN` | web, sync | sin definir = apagado: el escaneo automático de Gmail/Drive está en pausa (nunca escanea con `GOOGLE_SYNC_ENABLED=off`) |
| `GOOGLE_LOGIN_ENABLED` | web | `on` por defecto: «Iniciar sesión con Google» (solo `openid email profile`, mismo cliente OAuth web y misma `OAUTH_REDIRECT_URI`). Independiente de `GOOGLE_SYNC_ENABLED`. La pantalla de consentimiento de OAuth debe estar **In production**: en *Testing* solo entran los test users |
| `MS_OAUTH_ENABLED` | web, sync | **apagado** por defecto: «Conectar con Microsoft» ni se muestra ni se acepta, y las variables `MS_*` no hacen falta. Outlook/Hotmail/Live se conectan por IMAP (`outlook.office365.com:993`) con contraseña de aplicación |
| `MS_CLIENT_ID` | web, sync | (solo con `MS_OAUTH_ENABLED=on`) ID de la aplicación de Microsoft Entra para «Conectar con Microsoft» (Outlook/Hotmail por Graph, `Mail.Read`); sin definir, la opción no se muestra (§8b) |
| `MS_CLIENT_SECRET` | web, sync | secreto: valor del *client secret* de esa aplicación (caduca: renovarlo antes de la fecha que elijas en Entra) |
| `MS_REDIRECT_URI` | web | opcional; por defecto `OAUTH_REDIRECT_URI`. Debe estar registrada tal cual (plataforma Web) en la aplicación |
| `APP_URL` | web | `https://<url-de-cuadrano-web>` (sin barra final); success/cancel_url de Stripe |
| `TELEGRAM_BOT_USERNAME` | web, bot | usuario del bot sin @; enlace t.me/<bot>?start=<código> |
| `OAUTH_REDIRECT_URI` | web | `https://<url-de-cuadrano-web>/` (idéntica a la registrada en el cliente OAuth) |
| `GOOGLE_OAUTH_CLIENT_JSON` | web | secreto: JSON del cliente OAuth *Web application* (alternativa: `GOOGLE_OAUTH_CLIENT_FILE` = ruta montada) |
| `TOKEN_ENC_KEY` | web, sync | secreto: clave Fernet; cifra los tokens de Google (`google_tokens`) y las contraseñas de aplicación del correo IMAP (`imap_cuentas`). **Si se pierde, todos los clientes deben reconectar Google y su correo IMAP** |
| `SYNC_SECRET` | sync | secreto aleatorio; Cloud Scheduler lo envía en `X-Sync-Secret` |

| `STRIPE_SECRET_KEY` | web, pay | secreto (`sk_test_...`/`sk_live_...`); crea las Checkout Sessions |
| `STRIPE_WEBHOOK_SECRET` | pay | secreto `whsec_...` del endpoint de webhook en Stripe |
| `SERVER_ROUTES` | sync, pay | `sync` (cuadrano-sync), `stripe` (cuadrano-pay), `all` por defecto (local) |
| `STRIPE_PRICE_*`, `EARLY_BIRD_LIMIT` | web, pay | opcional; por defecto los precios TEST de `config.py` y 100 plazas |

## Stripe
- Webhook: `POST https://<cuadrano-pay>/stripe/webhook` (Stripe Dashboard > Developers > Webhooks), eventos
  `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`.
  `cuadrano-pay` es publico (Stripe llama sin credenciales de Google; la proteccion es la firma) y solo sirve
  `/stripe/webhook` y `/healthz` (`SERVER_ROUTES=stripe`); `cuadrano-sync` sigue privado y solo sirve `/sync` y `/healthz`.
- `printf '%s' 'sk_...' | gcloud secrets create STRIPE_SECRET_KEY --data-file=-` y lo mismo con `STRIPE_WEBHOOK_SECRET`;
  anadirlos a cuadrano-pay (y `STRIPE_SECRET_KEY` a la web) y dar acceso al service account. Desplegar:
```bash
gcloud run deploy cuadrano-pay --image $IMAGE --service-account $SA --allow-unauthenticated \
  --command python --args=-m,integrations.sync_server --memory 512Mi --min-instances 0 \
  --set-env-vars SERVER_ROUTES=stripe \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,STRIPE_SECRET_KEY=STRIPE_SECRET_KEY:latest,STRIPE_WEBHOOK_SECRET=STRIPE_WEBHOOK_SECRET:latest
PAY_URL=$(gcloud run services describe cuadrano-pay --format='value(status.url)')   # endpoint: $PAY_URL/stripe/webhook
```

## 0. Cuentas (manual, en el navegador)
1. Google Cloud: crear/elegir cuenta de facturación (billing account).
2. Neon (https://neon.tech): crear cuenta.
3. Instalar gcloud CLI y `gcloud auth login` (lo haces tú).

## 1. Proyecto, facturación y APIs
```bash
export PROJECT_ID=your-gcp-projectXXXX   # único global
export REGION=europe-southwest1
gcloud projects create $PROJECT_ID --name="Cuadrano"
gcloud billing accounts list
gcloud billing projects link $PROJECT_ID --billing-account=XXXXXX-XXXXXX-XXXXXX
gcloud config set project $PROJECT_ID
gcloud config set run/region $REGION
gcloud services enable run.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com aiplatform.googleapis.com cloudbuild.googleapis.com
```

## 2. Artifact Registry
```bash
gcloud artifacts repositories create cuadrano --repository-format=docker --location=$REGION
export IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/cuadrano/app:$(git rev-parse --short HEAD)
```

## 3. Neon Postgres (EU Frankfurt)
1. Neon console → New Project → Region **AWS Europe Central 1 (Frankfurt)**, Postgres 16+, nombre `cuadrano`.
2. Copiar la connection string **pooled** (`...-pooler...neon.tech/neondb?sslmode=require`).
3. Migrar los datos locales (desde tu PC, una vez):
```powershell
$env:DATABASE_URL="postgresql://USER:PASS@HOST/neondb?sslmode=require"
.\.venv\Scripts\python.exe scripts\migrate_sqlite_to_pg.py facturas.db
Remove-Item Env:DATABASE_URL
```
(Idempotente: puedes relanzarlo; no duplica filas.)

## 4. Secret Manager
```bash
printf '%s' 'postgresql://...'          | gcloud secrets create DATABASE_URL --data-file=-
printf '%s' '<token de BotFather>'      | gcloud secrets create TELEGRAM_TOKEN --data-file=-
python -c "import secrets;print(secrets.token_urlsafe(32),end='')" | gcloud secrets create TELEGRAM_WEBHOOK_SECRET --data-file=-
gcloud secrets create GOOGLE_OAUTH_CLIENT --data-file=client_web.json   # JSON descargado del cliente OAuth "Web application" (ver §8)
python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode(),end='')" | gcloud secrets create TOKEN_ENC_KEY --data-file=-
python -c "import secrets;print(secrets.token_urlsafe(32),end='')" | gcloud secrets create SYNC_SECRET --data-file=-
```

## 5. Service account con permisos mínimos
```bash
gcloud iam service-accounts create cuadrano-run --display-name="Cuadrano Cloud Run"
export SA=cuadrano-run@$PROJECT_ID.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT_ID --member=serviceAccount:$SA --role=roles/aiplatform.user
for s in DATABASE_URL TELEGRAM_TOKEN TELEGRAM_WEBHOOK_SECRET GOOGLE_OAUTH_CLIENT TOKEN_ENC_KEY SYNC_SECRET; do
  gcloud secrets add-iam-policy-binding $s --member=serviceAccount:$SA --role=roles/secretmanager.secretAccessor
done
export BUCKET=$PROJECT_ID-cuadrano-datos
gcloud storage buckets create gs://$BUCKET --location=$REGION --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets add-iam-policy-binding gs://$BUCKET --member=serviceAccount:$SA --role=roles/storage.objectAdmin
```

## 6. Build y deploy
```bash
gcloud builds submit --tag $IMAGE .

gcloud run deploy cuadrano-web --image $IMAGE --service-account $SA --no-allow-unauthenticated \
  --memory 1Gi --session-affinity --timeout 3600 \
  --set-env-vars LLM_PROVIDER=vertex,GCP_PROJECT=$PROJECT_ID,GCP_LOCATION=eu,STORAGE=gcs,GCS_BUCKET=$BUCKET,GOOGLE_AUTH_MODE=web \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,GOOGLE_OAUTH_CLIENT_JSON=GOOGLE_OAUTH_CLIENT:latest,TOKEN_ENC_KEY=TOKEN_ENC_KEY:latest
WEB_URL=$(gcloud run services describe cuadrano-web --format='value(status.url)')
gcloud run services update cuadrano-web --update-env-vars OAUTH_REDIRECT_URI=$WEB_URL/,APP_URL=$WEB_URL
# cuadrano-web es PRIVADA: no usar --allow-unauthenticated ni dar roles/run.invoker a allUsers.
# Acceso: gcloud run services proxy cuadrano-web --region $REGION --port=8090
# Redespliegues: solo cambiar la imagen/variables (conserva IAM, secretos y env):
#   gcloud run services update cuadrano-web --image $IMAGE --update-env-vars TELEGRAM_BOT_USERNAME=<bot>

gcloud run deploy cuadrano-bot --image $IMAGE --service-account $SA --allow-unauthenticated \
  --command python --args=-m,integrations.telegram_bot --memory 1Gi --min-instances 0 \
  --set-env-vars LLM_PROVIDER=vertex,GCP_PROJECT=$PROJECT_ID,GCP_LOCATION=eu,TELEGRAM_MODE=webhook,STORAGE=gcs,GCS_BUCKET=$BUCKET \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,TELEGRAM_TOKEN=TELEGRAM_TOKEN:latest,TELEGRAM_WEBHOOK_SECRET=TELEGRAM_WEBHOOK_SECRET:latest

BOT_URL=$(gcloud run services describe cuadrano-bot --format='value(status.url)')
gcloud run services update cuadrano-bot --update-env-vars TELEGRAM_WEBHOOK_URL=$BOT_URL
```
(`--allow-unauthenticated` en el bot es necesario porque Telegram llama sin credenciales de Google; la protección es el secret token.)

## 6b. Sync programado (Cloud Scheduler → cuadrano-sync)
`POST /sync` sincroniza Gmail/Drive y procesa todos los clientes; exige `X-Sync-Secret` (comparado con `hmac.compare_digest`).
Además el servicio es privado: Scheduler llama con un token OIDC de la SA (doble protección).
```bash
gcloud run deploy cuadrano-sync --image $IMAGE --service-account $SA --no-allow-unauthenticated \
  --command python --args=-m,integrations.sync_server --memory 1Gi --timeout 1800 --max-instances 1 --concurrency 1 \
  --set-env-vars SERVER_ROUTES=sync,LLM_PROVIDER=vertex,GCP_PROJECT=$PROJECT_ID,GCP_LOCATION=eu,STORAGE=gcs,GCS_BUCKET=$BUCKET,GOOGLE_AUTH_MODE=web \
  --set-secrets DATABASE_URL=DATABASE_URL:latest,TOKEN_ENC_KEY=TOKEN_ENC_KEY:latest,SYNC_SECRET=SYNC_SECRET:latest
SYNC_URL=$(gcloud run services describe cuadrano-sync --format='value(status.url)')
gcloud run services add-iam-policy-binding cuadrano-sync --member=serviceAccount:$SA --role=roles/run.invoker

gcloud services enable cloudscheduler.googleapis.com
gcloud scheduler jobs create http cuadrano-sync-diario --location=$REGION \
  --schedule="0 6 * * *" --time-zone="Europe/Madrid" \
  --uri="$SYNC_URL/sync" --http-method=POST \
  --headers="X-Sync-Secret=$(gcloud secrets versions access latest --secret=SYNC_SECRET)" \
  --oidc-service-account-email=$SA --oidc-token-audience=$SYNC_URL \
  --attempt-deadline=1800s
# probar ya: gcloud scheduler jobs run cuadrano-sync-diario --location=$REGION
```
Nota: el valor de la cabecera queda guardado en la definición del job (visible para quien pueda leer jobs de Scheduler). Si rotas `SYNC_SECRET`, actualiza el job con `gcloud scheduler jobs update http ... --update-headers=X-Sync-Secret=...`.

## 7. Webhook de Telegram
Al arrancar en modo webhook, el bot llama a `setWebhook(url=$TELEGRAM_WEBHOOK_URL/telegram, secret_token=...)` él mismo.
Comprobar (no imprime el token si lo lees del secreto en una variable):
```bash
TOKEN=$(gcloud secrets versions access latest --secret=TELEGRAM_TOKEN)
curl -s "https://api.telegram.org/bot$TOKEN/getWebhookInfo"
```
No hace falta nada en BotFather. Para volver a polling en local: `deleteWebhook` (`curl -s "https://api.telegram.org/bot$TOKEN/deleteWebhook"`), si no, polling falla con *Conflict*.

## 8. Google OAuth (Gmail/Drive)
1. Console → APIs & Services → OAuth consent screen: tipo External, nombre Cuadrano, dominio de la web, scopes `drive.readonly` y `gmail.readonly` (restringidos → requiere verificación de Google para usuarios externos; en pruebas, añadir test users).
2. Credentials → Create OAuth client ID → **Web application**; Authorized redirect URIs: `https://<url-de-cuadrano-web>/` (y el dominio propio cuando lo mapees). Mantener `http://localhost:8501/` para dev.
3. Descargar el JSON → secreto `GOOGLE_OAUTH_CLIENT` (§4).
Con `GOOGLE_AUTH_MODE=web` la pantalla *Sources* muestra "Connect Google": redirige a Google y vuelve a `OAUTH_REDIRECT_URI`
con `code`+`state`; `app.py` valida el `state` (Fernet firmado, caduca a 10 min, incluye PKCE) y guarda el token cifrado en `google_tokens`.
El sync lo lee de ahí, lo refresca y lo re-guarda. En local (`desktop`) sigue el flujo de siempre con `credentials.json`/`token*.json`.
Los clientes existentes deben conectar Google una vez desde la web (los `token*.json` locales no se migran).

## 8b. Microsoft (Outlook, Hotmail, Live y Microsoft 365 por Graph) — desactivado (`MS_OAUTH_ENABLED=off`)
Hoy Outlook, Hotmail y Live se conectan por IMAP con una contraseña de aplicación. Esto es solo para activarlo más adelante.
Outlook.com ya no acepta contraseñas (ni de aplicación) por IMAP; estas cuentas se conectan con OAuth y se leen por
Microsoft Graph con `Mail.Read` (solo lectura). Registro en https://entra.microsoft.com (o portal.azure.com → Microsoft Entra ID):
1. **App registrations → New registration**: nombre `Cuadrano`; *Supported account types*: **Accounts in any organizational
   directory and personal Microsoft accounts**; *Redirect URI*: plataforma **Web**, `https://app.cuadrano.com/` (la misma
   `OAUTH_REDIRECT_URI`, con la barra final). Para dev, añade también `http://localhost:8501/`.
2. **Overview**: copia el *Application (client) ID* → `MS_CLIENT_ID`.
3. **Certificates & secrets → New client secret** (caducidad 24 meses, apúntala): copia el **Value** (no el *Secret ID*):
   `printf '%s' '<value>' | gcloud secrets create MS_CLIENT_SECRET --data-file=-` y da acceso al service account (§5).
4. **API permissions → Add a permission → Microsoft Graph → Delegated**: `Mail.Read`, `offline_access`, `openid`, `email`.
   Quita `User.Read` (no se usa). Ninguno pide consentimiento de administrador para cuentas personales.
5. **Branding & properties**: nombre, logo, *Home page* `https://cuadrano.com`, *Terms* `https://cuadrano.com/terminos`,
   *Privacy* `https://cuadrano.com/privacidad`. **Publisher verification** (ID de Microsoft Cloud Partner Program) quita el
   aviso «no verificado» y hace falta para que usuarios de otras organizaciones puedan dar su consentimiento.
6. Cloud Run (web y sync): `--update-env-vars MS_CLIENT_ID=<id> --update-secrets MS_CLIENT_SECRET=MS_CLIENT_SECRET:latest`.
El botón vuelve a `app.cuadrano.com/?code=…&state=ms.…`; `app.py` lo manda a `core.ms_oauth.completar`, que guarda el refresh
token cifrado en `imap_cuentas` (tipo `microsoft`). El sync (`core.ms_mail`) pide un access token en cada ejecución.

## Pendientes / limitaciones conocidas
- **Almacenamiento**: con `STORAGE=gcs` los ficheros van a `gs://$BUCKET/sync/<cid>/...` y `archivo/<cid>/<año>/T<n>/<tipo>/...`; se procesan desde una caché en el directorio temporal. Los ficheros ya existentes en `datos/` local no se suben solos (`gcloud storage cp -r datos/sync datos/archivo gs://$BUCKET/` si se quieren).
- **Postgres**: `core/db.py` emula `PRAGMA table_info`, `lastrowid` (clientes/usuarios) y `rowid` (columna BIGSERIAL en facturas). SQL nuevo debe evitar sintaxis solo-SQLite (`INSERT OR ...`, `sqlite_master`, funciones SQLite). Scripts sueltos de la raíz y `tests/` siguen usando sqlite3 directamente (solo dev).
- **Streamlit en Cloud Run**: websockets OK; usar `--session-affinity`; sesiones se pierden al escalar a 0.
- **Gemini**: `gemini-3.8-flash` en `GCP_LOCATION=eu` (verificado 2026-10-16 en https://cloud.google.com/vertex-ai/generative-ai/docs/models/gemini/3-8-flash y https://cloud.google.com/vertex-ai/generative-ai/docs/learn/locations). Cloud Run sigue en Madrid; solo la llamada al modelo va al endpoint UE.

## 9. Web estática y proxy (Cloudflare Worker `cuadrano-proxy`)
`cuadrano.com` (landing/) y `app.cuadrano.com` (proxy a cuadrano-web en Cloud Run, con cabeceras de seguridad) los sirve
un único Worker, guardado en `deploy/cloudflare/` (`worker.js` + `wrangler.jsonc`). Para publicar cambios de la web:
```powershell
python tools/build_landing.py            # regenera landing/ desde ui/pricing.py y ui/public_pages.py
cd deploy/cloudflare
npx wrangler@4 login                     # solo la primera vez (abre el navegador)
npx wrangler@4 deploy                    # sube solo los archivos que cambian
```

## 10. API v1 para la app nueva (`api/`, aún sin desplegar)
La app de `redesign/` (rama `redesign`) habla con `api/` (Starlette, contrato en `redesign/API_CONTRACT.md`). Mismo código,
misma imagen y misma BD que `cuadrano-web`; se arranca con `python -m api.main` (rutas bajo `/v1`, `GET /healthz`).
- Servicio nuevo, p. ej. `cuadrano-api`, con `--command python --args=-m,api.main` y los mismos secretos que la web
  (`DATABASE_URL`, `TOKEN_ENC_KEY`, `GOOGLE_OAUTH_CLIENT_JSON`, `STRIPE_*`, `RESEND_API_KEY`, `INBOUND_EMAIL_SECRET`, `GCS_BUCKET`).
- Variables: `API_PUBLIC_URL` (https://api.cuadrano.com/v1), `API_APP_URL` (https://app.cuadrano.com), `API_ORIGINS`
  (por defecto la app y la web) y `API_COOKIE_DOMAIN` (por defecto `.cuadrano.com`; cookie `cq_api`, HttpOnly, Secure, SameSite=Lax).
- En el cliente OAuth de Google, añadir las URIs de vuelta `https://api.cuadrano.com/v1/auth/google/callback` (login) y
  `https://api.cuadrano.com/v1/sources/google/callback` (Gmail/Drive beta).
- DNS/Worker: `api.cuadrano.com` debe llegar a este servicio (el Worker `cuadrano-proxy` hoy solo atiende cuadrano.com y app.).
- Los trabajos de «Sincronizar» (`/jobs/{id}`) viven en memoria: con varias instancias, usar `--session-affinity` o `max-instances=1`.
