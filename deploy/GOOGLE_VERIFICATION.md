# Verificación de Google (OAuth: Gmail y Drive)

Proyecto: `your-gcp-project` · Cliente OAuth: *Web application* · Redirect: `https://app.cuadrano.com/`
Permisos que pide la app (config.GOOGLE_SCOPES): `gmail.readonly` y `drive.readonly`. **Los dos son "restringidos"**: además
de la revisión normal, Google exige un vídeo de demostración y una **evaluación de seguridad CASA anual** hecha por un
laboratorio autorizado (la pagas tú al laboratorio; tarda semanas). Google no cobra por la revisión.

Mientras la app esté en modo **Testing**: máximo 100 usuarios de prueba (añadidos a mano en *Audience*) y los tokens de
Google **caducan a los 7 días**, así que los usuarios del piloto tienen que volver a pulsar «Conectar Google» cada semana.

---

## 0. Antes de enviar (lo haces tú)

1. **Correo `soporte@cuadrano.com`** (es el contacto de la web, la privacidad y la pantalla de consentimiento):
   - Cloudflare → cuadrano.com → *Email* → *Email Routing* → *Routing rules* → *Create address*:
     `soporte` → *Send to an email* → tu Gmail. (Una regla con nombre tiene prioridad sobre el *catch-all*/Worker de
     `facturas+…`, así que no se pierde.) Envía un correo de prueba a `soporte@cuadrano.com` y comprueba que llega.
   - Cuenta de Google para esa dirección: <https://accounts.google.com/signup> → *Usar mi dirección de correo actual* →
     `soporte@cuadrano.com` → el código de verificación te llegará reenviado a tu Gmail. Nombre: **Cuadrano** (o *Equipo de Cuadrano*).
   - Google Cloud → *IAM* → *Conceder acceso* → `soporte@cuadrano.com` con rol **Propietario** (para que se pueda elegir como
     correo de asistencia). Acepta la invitación desde esa cuenta.
   - Para responder *desde* esa dirección en Gmail: *Configuración → Cuentas → Enviar como* (con el SMTP de Resend cuando lo tengas).
2. **Search Console**: añade la propiedad de dominio `cuadrano.com` (registro TXT en Cloudflare). El dominio de la página
   de inicio y de la política tiene que estar verificado por una cuenta que sea propietaria/editora del proyecto.
3. ~~Publicar la web con la política nueva~~ **Hecho (17 oct 2026)**: <https://cuadrano.com/privacidad> ya muestra el
   apartado *8. Datos de Google* y `soporte@cuadrano.com` (Worker `cuadrano-proxy`, ver README_DEPLOY §9).
4. ~~Desplegar la app~~ **Hecho (17 oct 2026)**: *Fuentes → Desconectar Google* está en producción.

## 1. Google Auth Platform → Branding

| Campo | Valor |
|---|---|
| App name | `Cuadrano` |
| User support email | `soporte@cuadrano.com` |
| App logo | `assets/google_logo_120.png` (120×120) |
| Application home page | `https://cuadrano.com` |
| Application privacy policy link | `https://cuadrano.com/privacidad` |
| Application terms of service link | `https://cuadrano.com/terminos` |
| Authorized domains | `cuadrano.com` |
| Developer contact information | `soporte@cuadrano.com` |

La política de la web y la de la app (`?page=privacy`) salen del mismo texto (`ui/public_pages.py`, la web se genera con
`python tools/build_landing.py`), así que son idénticas, como pide Google.

## 2. Data access (scopes)

Deja **solo** estos dos (quita cualquier otro, p. ej. `drive` completo):
- `https://www.googleapis.com/auth/gmail.readonly`
- `https://www.googleapis.com/auth/drive.readonly`

Justificaciones (en inglés, para pegar en el formulario):

**gmail.readonly**
> Cuadrano is a bookkeeping tool for self-employed people and small businesses in Spain. When a user connects Gmail,
> Cuadrano automatically finds their invoices: it searches messages received and sent since 1 January of the previous year (the current
> and the previous tax year, which is what a Spanish freelancer still has to file: Q4 VAT, the annual VAT summary and the
> annual income-tax return) that have PDF, spreadsheet, document, XML or image attachments, downloads those attachments and
> checks whether each one is an invoice issued by or to the user's tax ID (NIF/CIF). After the first sync only new mail is
> searched. Files that are not invoices, or are duplicates, are deleted and never downloaded again. For each invoice we
> extract supplier, tax ID, date, number, taxable base, VAT, withholding and total, classify it as income or expense, and
> show it in the user's review inbox, invoice lists, quarterly VAT (Modelo 303) and income-tax (Modelo 130) figures and
> CSV export. We never send, modify or delete email, and we do not store message subjects or bodies.
> A narrower scope does not work: gmail.metadata cannot read attachments, and the send/compose/labels scopes do not allow
> reading messages. Finding invoices automatically across the mailbox is the core feature; asking users to pick every
> invoice email by hand would defeat its purpose. Users who prefer not to grant access can forward invoices to their
> Cuadrano address, send them via Telegram or upload them instead.

**drive.readonly**
> Many freelancers keep invoices in Google Drive, often in folders shared with them by suppliers or their accountant.
> When a user connects Drive, Cuadrano searches PDF, spreadsheet (Google Sheets are exported to PDF), document and XML
> files modified since 1 January of the previous year, downloads them and checks whether each one is an invoice for the
> user's tax ID. Non-invoices and duplicates are deleted and never downloaded again; invoices are processed exactly as described for Gmail. Cuadrano never creates,
> modifies, moves or deletes Drive files.
> drive.file only gives access to files created by the app or picked one by one, so it cannot find invoices that arrive
> in shared folders over time, and drive.metadata.readonly cannot download file contents.

Ventana de búsqueda: `config.scan_desde()` = 1 de enero del año anterior; avanza sola cada 1 de enero. Si algún día
se cambia, actualiza también la privacidad (`ui/public_pages.py`, apartado 8) y estas justificaciones.

Aviso honesto: Google suele preguntar por qué `drive.readonly` y no `drive.file` (+ Google Picker). Si rechazan Drive,
la salida es cambiar a `drive.file` con un selector de archivos en *Fuentes*; Gmail se puede aprobar por separado.

## 3. Vídeo de demostración (2-4 min, YouTube **oculto/unlisted**)

Requisitos de Google: mostrar todo el flujo de OAuth con la pantalla de consentimiento **en inglés** (selector de idioma
abajo a la izquierda), con el nombre de la app y los permisos exactos, y enseñar cómo la app usa cada permiso. Graba con
una cuenta de Google de prueba que tenga facturas de ejemplo (`python gen_test_facturas.py` genera PDFs ficticios: mándate
uno por correo como adjunto y sube otro a Drive). Usa una cuenta de Cuadrano **Pro** para que se vean *Impuestos* y *Exportar*.
Graba la pantalla con la barra de direcciones visible (Windows: *Win+Alt+R* o Clipchamp/OBS) y narra o subtitula en inglés.

| # | Pantalla | Qué decir / enseñar |
|---|---|---|
| 1 | `https://cuadrano.com` | "This is Cuadrano, a bookkeeping app for Spanish freelancers. Project your-gcp-project." Baja hasta el pie y abre **Privacidad** → apartado *8. Datos de Google*. |
| 2 | `https://app.cuadrano.com` → Iniciar sesión | Entra con la cuenta de prueba (que se vea la URL). |
| 3 | *Fuentes* → **Conectar Google (Gmail / Drive)** | Elige la cuenta de Google de prueba. |
| 4 | Pantalla de consentimiento | Cambia el idioma a **English**. Señala el nombre *Cuadrano* y los dos permisos de solo lectura. **Haz zoom en la barra de direcciones para que se lea `client_id=…`**. Marca las dos casillas → *Continue*. |
| 5 | Vuelta a *Fuentes* | Se ve "Google conectado como … · Gmail y Drive en solo lectura". Pulsa **Sincronizar ahora**. |
| 6 | Gmail (otra pestaña) | Enseña el correo con la factura PDF adjunta. "Cuadrano reads only the attachment, read-only." |
| 7 | Cuadrano → *Bandeja de revisión* / *Todas las facturas* | La factura aparece con la fuente **G** (Gmail); abre el detalle: proveedor, NIF, base, IVA, total. |
| 8 | Drive (otra pestaña) → Cuadrano | Enseña el PDF en Drive y luego la factura con la fuente **D** en Cuadrano. |
| 9 | *Impuestos* y *Exportar* | "Extracted data is used for the quarterly VAT and income tax figures and the CSV export." |
| 10 | *Fuentes* → **Desconectar Google** | Sale el mensaje de acceso revocado. Abre <https://myaccount.google.com/permissions> y enseña que Cuadrano ya no tiene acceso. |

## 4. Enviar y CASA

1. *Audience* → **Publish app** (pasa a *In production*) → *Verification Center* → *Prepare for verification*: rellena
   lo anterior, pega el enlace del vídeo y envía.
2. Google responde por correo (a la cuenta del proyecto / contacto del desarrollador). Contesta siempre en ese mismo hilo.
3. Cuando lo pidan, haz la **evaluación CASA** (nivel 2) con uno de los laboratorios autorizados que indique Google
   (App Defense Alliance). Te pedirán, entre otras cosas, cifrado de tokens (Fernet, ya está), HTTPS, control de acceso
   por cliente en la BD y una política de borrado; guarda la carta de validación: se renueva cada 12 meses.
