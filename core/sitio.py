"""cuadrano.com and the logged-out pages of app.cuadrano.com, in Spanish and English: landing, legal pages and 404.

Pure Python (no Streamlit): the app (ui/landing.py, ui/public_pages.py) and the static build of cuadrano.com
(tools/build_landing.py) render the same copy, prices and legal texts from here, so the two sites can't drift apart.
Legal texts carry the owner's real details; never invent company data. The Spanish legal texts are the binding ones."""
import html
import re
from datetime import date

CONTACT = "soporte@cuadrano.com"   # contact address on every page: change it here only
APP = "https://app.cuadrano.com"
WEB = "https://cuadrano.com"
LANGS = ("es", "en")

PILOT = {"es": "Cuadrano está en fase piloto · plazas limitadas para usuarios de prueba.",
         "en": "Cuadrano is in its pilot phase · limited spots for test users."}
PILOT_LINK = {"es": "¿Algo no cuadra? Escríbenos", "en": "Something off? Write to us"}

# ---------- plans (also the in-app Plan screen, ui/pricing.py) ----------
NM = {"Free": "Gratis"}  # Spanish display name; internal plan names stay English
PLANS = [
    ("Free", 0, 0, None, ["Lectura de facturas con IA", "Tu buzón de correo (IMAP): 1 escaneo por semana", "Subida manual de facturas", "Hasta 10 facturas / mes",
        "Panel + ingresos / gastos", "Modelos 303 y 130", "1 negocio"], ["Gmail, Drive y Telegram"]),
    ("Pro", 12, 120, "El más elegido", ["Hasta 1.000 facturas / mes", "Gmail, Drive y Telegram (también en la prueba de 14 días)", "Gmail y Drive directos (primeras 100 cuentas)",
        "IA que aprueba sola lo seguro", "Modelo 303 y 130 preparados", "CSV para tu gestor"], []),
    ("Premium", 29, 290, "Próximamente", ["Todo lo de Pro", "Conexión bancaria", "Asistente de facturas (chat)", "Todos los modelos (390, 347…)", "Ayuda con la presentación"], []),
]
PLAN_EN = {  # English badge and features of each plan in PLANS
    "Free": (None, ["AI invoice reading", "Your mailbox (IMAP): 1 scan a week", "Manual invoice upload", "Up to 10 invoices / month",
                    "Dashboard + income / expenses", "Modelo 303 and 130", "1 business"]),
    "Pro": ("Most popular", ["Up to 1,000 invoices / month", "Gmail, Drive and Telegram (also during the 14-day trial)", "Direct Gmail and Drive (first 100 accounts)",
                             "AI that approves the safe ones on its own", "Modelo 303 and 130 prepared", "CSV for your accountant"]),
    "Premium": ("Coming soon", ["Everything in Pro", "Bank connection", "Invoice assistant (chat)", "All tax forms (390, 347…)", "Help with filing"]),
}
EARLY_TOTAL = 100
EARLY = (9, 90)   # early bird, IVA incluido, de por vida para los primeros 100 usuarios
STD = (12, 120)


def _plan(name: str) -> tuple:
    return next(p for p in PLANS if p[0] == name)


def plan_name(lang: str, name: str) -> str:
    return name if lang == "en" else NM.get(name, name)


def plan_badge(lang: str, name: str) -> str | None:
    return PLAN_EN[name][0] if lang == "en" else _plan(name)[3]


def plan_features(lang: str, name: str) -> list[str]:
    return PLAN_EN[name][1] if lang == "en" else _plan(name)[4]


def billing(lang: str = "es") -> str:
    """Billing sentence for the terms, built from PLANS (same numbers as the pricing cards, so they can't drift)."""
    en, parts = lang == "en", []
    for name, pm, py, badge, _yes, _no in PLANS:
        soon = (badge or "").lower() == "próximamente"
        if not pm:
            parts.append(f"The {name} plan has no cost." if en else f"El plan {NM.get(name, name)} no tiene coste.")
        elif name == "Pro":
            parts.append(f"Pro: {STD[0]} €/month or {STD[1]} €/year (launch offer: {EARLY[0]} €/month or {EARLY[1]} €/year for life for the first {EARLY_TOTAL} users)."
                         if en else f"Pro: {STD[0]} €/mes o {STD[1]} €/año (oferta de lanzamiento: {EARLY[0]} €/mes o {EARLY[1]} €/año de por vida "
                         f"para los primeros {EARLY_TOTAL} usuarios).")
        else:
            parts.append(f"{name}{' (coming soon)' if soon else ''}: {pm} €/month or {py} €/year." if en
                         else f"{NM.get(name, name)}{' (próximamente)' if soon else ''}: {pm} €/mes o {py} €/año.")
    if en:
        return ("Plans are described on the pricing page. " + " ".join(parts) +
                " All prices include VAT and are charged in advance through Stripe.")
    return ("Los planes se describen en la página de precios. " + " ".join(parts) +
            " Todos los precios son con IVA incluido y se cobran por adelantado a través de Stripe.")


# ---------- legal pages (@@CONTACT@@ and @@PRIVACY@@ are filled in by page_body) ----------
_TNOTE = '<p class="cqs-tnote">This translation is provided for convenience; the Spanish version prevails in case of discrepancy.</p>'
PAGES = {
"es": {
"privacy": """<div class="eyebrow">LEGAL</div><h1>Política de privacidad</h1><p>Última actualización: 22 de octubre de 2026</p>
<h2>1. Responsable del tratamiento</h2><p>El responsable es <b>Yahya El Hmidi Yousfi</b> (titular de Cuadrano), NIF <b>[NIF]</b>, con domicilio en <b>17600 Figueres (Girona), España</b>. Contacto: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>
<h2>2. Qué datos recogemos</h2><ul><li><b>Datos de cuenta:</b> correo electrónico y contraseña (guardada como hash) o, si entras con Google, tu nombre y un identificador de tu cuenta de Google.</li><li><b>Datos del negocio:</b> tu NIF/CIF y nombre comercial.</li>
<li><b>Facturas y datos extraídos:</b> archivos que nos reenvías por correo, mandas por Telegram o subes (y, si la conectas, de tu cuenta de Google), y los datos leídos de ellos (proveedor, NIF/CIF, fechas, importes, IVA, IRPF).</li>
<li><b>Correos que reenvías:</b> los adjuntos de los correos que reenvías a tu dirección de Cuadrano y, para activar el reenvío, el código y el enlace del correo con el que Gmail lo confirma; el detalle está en el apartado 8.</li>
<li><b>Buzón de correo conectado (solo si lo conectas, que es opcional):</b> tu dirección de correo, una contraseña de aplicación guardada cifrada y los adjuntos de tus correos recibidos y enviados que pueden ser facturas; el detalle está en el apartado 8.</li>
<li><b>Datos de Google (solo si conectas tu cuenta, que es opcional):</b> adjuntos de Gmail y archivos de Google Drive que pueden ser facturas, y la dirección de la cuenta conectada; el detalle está en el apartado 8.</li><li><b>Datos técnicos:</b> registros esenciales para operar y proteger el servicio.</li></ul>
<h2>3. Para qué los usamos</h2><ul><li>Para prestar el servicio: encontrar, leer, clasificar y guardar tus facturas, y preparar tus cifras de los modelos 303/130 y las exportaciones.</li><li>Para gestionar tu cuenta y tu suscripción.</li><li>Para mantener el servicio seguro y cumplir obligaciones legales.</li></ul>
<h2>4. Base legal</h2><ul><li>Ejecución del contrato contigo (art. 6.1.b RGPD) para el propio servicio.</li><li>Obligaciones legales (art. 6.1.c), p. ej. conservación de registros fiscales y contables de la facturación.</li><li>Interés legítimo (art. 6.1.f) para la seguridad y la prevención del fraude.</li></ul>
<h2>5. Dónde se tratan tus datos</h2><p>Tus documentos y datos se guardan en la Unión Europea: la aplicación y los archivos en Google Cloud (Madrid) y la base de datos en Neon (Fráncfort). La lectura con IA se hace en la región UE de Google Cloud. Algunos proveedores de red y correo (Cloudflare, Resend) pueden tratar datos fuera del EEE; en ese caso nos basamos en garantías adecuadas: las Cláusulas Contractuales Tipo de la Comisión Europea y, cuando aplica, el Marco de Privacidad de Datos UE-EE. UU.</p>
<h2>6. Cuánto tiempo los conservamos</h2><p>Conservamos tus datos mientras tu cuenta esté activa. Puedes eliminar tu cuenta cuando quieras en <b>Ajustes → Eliminar cuenta</b>: borramos al momento tus documentos, los datos extraídos, el buzón de reenvío, la vinculación de Telegram, la contraseña de tu buzón de correo conectado y los tokens de Google (que además revocamos). Las copias de seguridad técnicas de nuestros proveedores desaparecen en un máximo de 30 días. Para evitar abusos, guardamos una huella cifrada de tu NIF/CIF (un hash irreversible, no el NIF en sí) junto con los contadores de la prueba gratuita, de las facturas del mes y de los escaneos de la semana; esta huella se conserva aunque borres la cuenta. Solo conservaríamos algo más si la ley nos obliga (por ejemplo, los datos de facturación de tu suscripción). Puedes revocar el acceso de Google en cualquier momento desde tu cuenta de Google.</p>
<h2>7. Encargados del tratamiento</h2><ul><li>Alojamiento de la aplicación y de los archivos: <b>Google Cloud (Google Ireland Ltd.), región europe-southwest1 (Madrid, UE)</b></li>
<li>Base de datos: <b>Neon Inc., Postgres gestionado en AWS eu-central-1 (Fráncfort, UE)</b></li>
<li>Lectura de documentos con IA: <b>Google Cloud (Gemini en Vertex AI, región UE)</b></li>
<li>Red, seguridad de la web y recepción de los correos que reenvías: <b>Cloudflare, Inc.</b></li>
<li>Correos de la cuenta (códigos de verificación y restablecer la contraseña): <b>Resend (Plus Five Five, Inc.), envío desde la UE</b></li>
<li>Pagos: <b>Stripe Payments Europe, Ltd. (Irlanda)</b></li>
<li>Si usas el bot de Telegram, las fotos y PDFs que le mandas pasan por <b>Telegram</b>, un servicio que eliges tú y que tiene sus propias condiciones y política de privacidad.</li></ul><p>No vendemos tus datos ni los usamos para publicidad.</p>
<h2 id="datos-de-google">8. Datos de Google (Gmail y Google Drive)</h2><p>Tus facturas llegan a Cuadrano desde tu buzón de correo conectado por IMAP en solo lectura (también en el plan Gratis), desde Gmail y Google Drive (con tu permiso, en solo lectura) y por Telegram (estas tres, en el plan Pro), o porque las subes tú a mano. Lo que sigue explica qué hacemos con los datos de Google si conectas tu cuenta. Las cuentas que ya reenviaban correos siguen funcionando como se explica más abajo.</p>
<p><b>Iniciar sesión con Google.</b> Si entras con Google, solo recibimos tu nombre, tu correo y un identificador de tu cuenta (permisos <code>openid</code>, <code>email</code> y <code>profile</code>) para crear tu cuenta o abrir tu sesión. No nos da ningún acceso a Gmail ni a Google Drive. Puedes retirarlo cuando quieras en <a href="https://myaccount.google.com/permissions" target="_blank">myaccount.google.com/permissions</a>; después podrás entrar con tu correo y una contraseña (créala en Ajustes o con «¿Olvidaste tu contraseña?»).</p>
<p>Conectar tu cuenta de Google directamente es opcional y, por ahora, solo está disponible en el plan Pro y para las primeras 100 cuentas. Si la conectas, Cuadrano pide dos permisos, los dos de <b>solo lectura</b>:</p>
<ul><li><b>Gmail (<code>gmail.readonly</code>):</b> buscamos los correos recibidos y enviados este año y el anterior que llevan adjuntos PDF, hojas de cálculo, documentos, XML o imágenes, y descargamos esos adjuntos. Abrimos el correo solo para localizar sus adjuntos: no guardamos el asunto ni el texto de tus correos. No podemos enviar, borrar ni modificar correos.</li>
<li><b>Google Drive (<code>drive.readonly</code>):</b> buscamos en tu Drive los PDF, hojas de cálculo, documentos y XML modificados este año o el anterior y los descargamos para ver si son facturas. No podemos crear, modificar, mover ni borrar archivos.</li>
<li><b>Tu cuenta de Google:</b> guardamos la dirección de correo de la cuenta conectada para mostrártela en la app.</li></ul>
<p><b>Para qué los usamos.</b> Solo para las funciones que ves en la app: comprobamos si cada adjunto o archivo es una factura tuya; los que no lo son (o están repetidos) se borran y no se vuelven a descargar. De las facturas guardamos el archivo y los datos que leemos de él (proveedor, NIF/CIF, fecha, número, base, IVA, IRPF y total) para tu bandeja de revisión, tus listados, los modelos 303 y 130 y las exportaciones.</p>
<p><b>Con quién los compartimos.</b> Para leer cada documento lo enviamos a Gemini en Vertex AI (Google Cloud, región UE), que actúa como encargado del tratamiento y no usa tus documentos para entrenar sus modelos. No transferimos datos de Google a nadie más, salvo que la ley nos obligue o tú nos lo pidas.</p>
<p><b>Dónde y cómo los protegemos.</b> Los archivos y datos se guardan en Google Cloud en la UE (Madrid). Los tokens de acceso de Google se guardan cifrados y solo los usa nuestro servidor para sincronizar. Todas las conexiones van cifradas (HTTPS).</p>
<p><b>Cuánto tiempo y cómo borrarlos.</b> Puedes desconectar Google cuando quieras en <b>Fuentes → Desconectar Google</b> (revocamos el acceso y borramos el token al momento) o en <a href="https://myaccount.google.com/permissions" target="_blank">myaccount.google.com/permissions</a>. Las facturas ya importadas siguen en tu cuenta hasta que la cierres (las borramos en 30 días) o nos pidas borrarlas escribiendo a <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>
<ul><li>No vendemos tus datos ni los usamos para publicidad.</li><li>No los usamos para entrenar modelos de IA generalistas.</li>
<li>Ninguna persona lee tus datos salvo con tu consentimiento, por motivos de seguridad o cuando la ley lo exija.</li></ul>
<p><b>Correos que reenvías y Telegram.</b> Cuando reenvías un correo a tu dirección de Cuadrano (o lo pones en CCO), lo recibimos a través de Cloudflare, extraemos sus adjuntos y los tratamos como cualquier otra factura. Si usas un filtro de Gmail, es Gmail quien reenvía los correos que cumplen el filtro que tú creas, y puedes cambiarlo o borrarlo cuando quieras en los ajustes de Gmail. Para activar el reenvío, Gmail nos manda un correo de confirmación: de él solo guardamos el código y el enlace de confirmación para mostrártelos en Fuentes, y nunca lo tratamos como una factura. No guardamos el correo completo, ni su asunto, ni su texto, y los adjuntos que no son facturas se borran. Con las fotos y PDFs que mandas al bot de Telegram hacemos lo mismo. Esas facturas pueden contener datos de tus clientes o proveedores (nombre, NIF, importes): los tratamos solo para llevar tu contabilidad, por tu cuenta y como encargados del tratamiento.</p>
<p><b>Buzón de correo conectado.</b> Si conectas tu buzón (Gmail, Outlook, Hotmail, Yahoo u otro) con una contraseña de aplicación, nuestro servidor entra en él por IMAP, siempre cifrado (SSL), y <b>solo en modo lectura</b>: abre tus carpetas de Recibidos y Enviados sin poder borrar, mover ni marcar como leído ningún correo. La primera vez mira los correos desde el inicio del año en curso (o del trimestre anterior, si empezó antes) y después, cada hora, solo los nuevos. Solo descargamos los adjuntos que pueden ser facturas: guardamos las facturas y los datos que leemos de ellas, y los adjuntos que no son facturas se borran. No guardamos el asunto ni el texto de tus correos. La contraseña de aplicación se guarda cifrada, no se muestra nunca y solo la usa nuestro servidor para leer tu correo. Puedes revocar el acceso cuando quieras: <b>Fuentes → Buzón de correo → Desconectar correo</b> borra al momento lo que guardamos, y también puedes borrar la contraseña de aplicación en tu proveedor (en Gmail, en <a href="https://myaccount.google.com/apppasswords" target="_blank">myaccount.google.com/apppasswords</a>; en Outlook, en <a href="https://account.microsoft.com/security" target="_blank">account.microsoft.com/security</a>). Si el acceso falla tres veces seguidas, dejamos de intentarlo hasta que vuelvas a conectar.</p>
<p>El uso y la transferencia a cualquier otra aplicación de la información recibida de las API de Google por parte de Cuadrano se ajustarán a la <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank">Política de datos de usuario de los servicios de API de Google</a>, incluidos los requisitos de Uso limitado.</p>
<h2>9. Tus derechos</h2><p>En <b>Ajustes</b> puedes descargar todos tus datos (incluidos los archivos originales) y eliminar tu cuenta. También puedes solicitar el acceso, la rectificación, la supresión, la limitación, la portabilidad y oponerte al tratamiento escribiendo a <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>. También puedes presentar una reclamación ante la Agencia Española de Protección de Datos (AEPD, www.aepd.es).</p>
<h2>10. Contacto</h2><p>Para cualquier duda sobre privacidad: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>""",
"terms": """<div class="eyebrow">LEGAL</div><h1>Condiciones del servicio</h1><p>Última actualización: 22 de octubre de 2026</p>
<h2>1. El servicio</h2><p>Cuadrano lo presta <b>Yahya El Hmidi Yousfi</b>, NIF <b>[NIF]</b>, con domicilio en <b>17600 Figueres (Girona), España</b>. Recoge y lee tus facturas y prepara cifras para ayudarte con tus declaraciones. Las facturas le llegan cuando las subes tú, desde tu buzón de correo conectado en solo lectura por IMAP (con una contraseña de aplicación que puedes revocar cuando quieras) o, en el plan Pro (también durante la prueba de 14 días), desde Gmail y Google Drive en solo lectura y por Telegram; la conexión con Gmail y Google Drive es, por ahora, solo para las primeras 100 cuentas.</p>
<h2>2. Tu cuenta</h2><p>Una cuenta cubre un negocio (1 NIF/CIF). Guarda bien tus credenciales. Eres responsable de los documentos que nos reenvías, conectas o subes.</p>
<h2>3. No es asesoramiento fiscal</h2><p>Cuadrano es una herramienta que organiza tus facturas y prepara un borrador de las cifras de los modelos 303, 130 y otros. No es asesoramiento fiscal ni sustituye a un gestor o asesor. Revisa siempre las cifras antes de presentar: Cuadrano no presenta nada ante Hacienda en tu nombre y no garantiza que la lectura automática sea exacta.</p>
<h2>4. Planes y facturación</h2><p>""" + billing("es") + " " + """Se renuevan automáticamente. Prueba gratuita: 14 días de Pro, una sola vez por NIF/CIF. Hace falta tarjeta: no se cobra nada hasta el día 15 y, si cancelas antes, no hay cargo. La conexión con Gmail, Google Drive y Telegram es solo del plan Pro (también durante la prueba de 14 días); la subida manual y el reenvío por email siguen disponibles en el plan Gratis.</p><p>Desistimiento y reembolso: si contratas Cuadrano Pro por primera vez, puedes desistir y pedir el reembolso íntegro de ese primer pago dentro de los 14 días naturales siguientes a la fecha en que se realizó, escribiéndonos desde el correo de tu cuenta; te devolveremos el importe por el mismo medio de pago en un plazo máximo de 14 días y la cuenta pasará al plan Gratis. Las renovaciones posteriores, mensuales o anuales, no son reembolsables: puedes cancelar en cualquier momento desde Ajustes y conservarás Pro hasta el final del periodo ya pagado, sin nuevos cargos.</p>
<h2>5. Uso aceptable</h2><p>No hagas un mal uso del servicio, no intentes acceder a datos de otros usuarios ni subas contenido ilícito.</p>
<h2>6. Responsabilidad</h2><p>Cuadrano es una herramienta de apoyo y no constituye asesoramiento fiscal. Eres tú quien revisa y presenta tus declaraciones, y eres responsable de ellas. La responsabilidad de Cuadrano se limita al importe que hayas pagado en los 12 meses anteriores al hecho que la origine, salvo en caso de dolo o culpa grave y sin perjuicio de los derechos que te reconoce la normativa de consumidores.</p>
<h2>7. Baja</h2><p>Puedes eliminar tu cuenta en cualquier momento en <b>Ajustes → Eliminar cuenta</b>; antes puedes descargar todos tus datos. Si tienes una suscripción activa, cancélala primero. Podemos suspender cuentas que incumplan estas condiciones.</p>
<h2>8. Ley aplicable</h2><p>Estas condiciones se rigen por la legislación española. Para cualquier controversia, las partes se someten a los juzgados y tribunales de Figueres, sin perjuicio de los derechos del consumidor a acudir a los de su domicilio.</p><h2>9. Contacto</h2><p><b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b></p>""",
"cookies": """<div class="eyebrow">LEGAL</div><h1>Cookies</h1><p>Cuadrano usa <b>solo cookies esenciales</b>: las necesarias para mantener tu sesión y que la app funcione de forma segura. No usamos cookies de analítica, publicidad ni seguimiento, por lo que no pedimos consentimiento de cookies.</p>
<h2>Cookies esenciales que usamos</h2><ul><li><b>Sesión:</b> mantiene tu sesión activa mientras usas la app.</li><li><b>Seguridad:</b> protege frente a falsificación de peticiones entre sitios.</li></ul>
<p>Si algún día añadimos cookies no esenciales, actualizaremos esta página y te pediremos antes tu consentimiento. Dudas: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>""",
"contact": """<div class="eyebrow">CONTACTO</div><h1>Escríbenos</h1><p>¿Dudas sobre Cuadrano, tu cuenta o tus datos? Escríbenos.</p>
<h2>Correo</h2><p><b>@@CONTACT@@</b> · te respondemos en menos de 24 h laborables.</p><p><a href="https://mail.google.com/mail/?view=cm&fs=1&to=@@CONTACT@@&su=Consulta%20sobre%20Cuadrano" target="_blank">Escribir desde Gmail</a> · <a href="mailto:@@CONTACT@@">Usar mi app de correo</a></p><h2>Solicitudes de privacidad</h2><p>Para acceso, borrado u otras solicitudes sobre tus datos, escribe a <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>. Consulta la <a href="@@PRIVACY@@">Política de privacidad</a>.</p>
<h2>Empresa</h2><p>Cuadrano · Yahya El Hmidi Yousfi · NIF [NIF] · 17600 Figueres (Girona), España</p>""",
},
"en": {
"privacy": """<div class="eyebrow">LEGAL</div><h1>Privacy policy</h1><p>Last updated: 22 October 2026</p>
""" + _TNOTE + """
<h2>1. Data controller</h2><p>The controller is <b>Yahya El Hmidi Yousfi</b> (owner of Cuadrano), NIF <b>[NIF]</b>, with address in <b>17600 Figueres (Girona), Spain</b>. Contact: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>
<h2>2. What data we collect</h2><ul><li><b>Account data:</b> email address and password (stored as a hash) or, if you sign in with Google, your name and an identifier of your Google account.</li><li><b>Business data:</b> your NIF/CIF (Spanish tax ID) and trade name.</li>
<li><b>Invoices and extracted data:</b> files you forward to us by email, send via Telegram or upload (and, if you connect it, from your Google account), and the data read from them (supplier, NIF/CIF, dates, amounts, VAT, IRPF withholding).</li>
<li><b>Emails you forward:</b> the attachments of the emails you forward to your Cuadrano address and, to turn forwarding on, the code and link of the email in which Gmail confirms it; details in section 8.</li>
<li><b>Connected mailbox (only if you connect it, which is optional):</b> your email address, an app password stored encrypted, and the attachments of your received and sent emails that may be invoices; details in section 8.</li>
<li><b>Google data (only if you connect your account, which is optional):</b> Gmail attachments and Google Drive files that may be invoices, and the address of the connected account; details in section 8.</li><li><b>Technical data:</b> logs essential to operate and protect the service.</li></ul>
<h2>3. What we use it for</h2><ul><li>To provide the service: finding, reading, classifying and storing your invoices, and preparing your figures for tax forms 303/130 and the exports.</li><li>To manage your account and your subscription.</li><li>To keep the service secure and comply with legal obligations.</li></ul>
<h2>4. Legal basis</h2><ul><li>Performance of the contract with you (Art. 6(1)(b) GDPR) for the service itself.</li><li>Legal obligations (Art. 6(1)(c)), e.g. keeping the tax and accounting records of billing.</li><li>Legitimate interest (Art. 6(1)(f)) for security and fraud prevention.</li></ul>
<h2>5. Where your data is processed</h2><p>Your documents and data are stored in the European Union: the application and the files on Google Cloud (Madrid) and the database on Neon (Frankfurt). AI reading takes place in Google Cloud's EU region. Some network and email providers (Cloudflare, Resend) may process data outside the EEA; in that case we rely on appropriate safeguards: the European Commission's Standard Contractual Clauses and, where applicable, the EU-U.S. Data Privacy Framework.</p>
<h2>6. How long we keep it</h2><p>We keep your data while your account is active. You can delete your account whenever you want in <b>Ajustes → Eliminar cuenta (Settings → Delete account)</b>: we immediately delete your documents, the extracted data, the forwarding mailbox, the Telegram link, the password of your connected mailbox and the Google tokens (which we also revoke). Our providers' technical backups disappear within 30 days at most. To prevent abuse, we keep a one-way hash of your NIF/CIF (not the NIF itself) together with the counters for the free trial, the month's invoices and the week's scans; this hash is kept even if you delete your account. We would only keep something longer if the law requires it (for example, the billing data of your subscription). You can revoke Google's access at any time from your Google account.</p>
<h2>7. Data processors</h2><ul><li>Hosting of the application and the files: <b>Google Cloud (Google Ireland Ltd.), region europe-southwest1 (Madrid, EU)</b></li>
<li>Database: <b>Neon Inc., managed Postgres on AWS eu-central-1 (Frankfurt, EU)</b></li>
<li>AI document reading: <b>Google Cloud (Gemini on Vertex AI, EU region)</b></li>
<li>Network, website security and receiving the emails you forward: <b>Cloudflare, Inc.</b></li>
<li>Account emails (verification codes and password resets): <b>Resend (Plus Five Five, Inc.), sent from the EU</b></li>
<li>Payments: <b>Stripe Payments Europe, Ltd. (Ireland)</b></li>
<li>If you use the Telegram bot, the photos and PDFs you send it go through <b>Telegram</b>, a service you choose that has its own terms and privacy policy.</li></ul><p>We do not sell your data or use it for advertising.</p>
<h2 id="google-data">8. Google data (Gmail and Google Drive)</h2><p>Your invoices reach Cuadrano from your mailbox connected by IMAP read-only (also on the Free plan), from Gmail and Google Drive (with your permission, read-only) and via Telegram (these three on the Pro plan), or because you upload them by hand. What follows explains what we do with Google data if you connect your account. Accounts that already forwarded emails keep working as explained below.</p>
<p><b>Sign in with Google.</b> If you sign in with Google, we only receive your name, your email address and an identifier of your account (the <code>openid</code>, <code>email</code> and <code>profile</code> permissions) to create your account or open your session. It gives us no access to Gmail or Google Drive. You can remove it whenever you want at <a href="https://myaccount.google.com/permissions" target="_blank">myaccount.google.com/permissions</a>; you can then sign in with your email and a password (create it in Ajustes (Settings) or with "Forgot your password?").</p>
<p>Connecting your Google account directly is optional and, for now, only available on the Pro plan and to the first 100 accounts. If you connect it, Cuadrano asks for two permissions, both <b>read-only</b>:</p>
<ul><li><b>Gmail (<code>gmail.readonly</code>):</b> we search the emails received and sent this year and last year that carry PDF, spreadsheet, document, XML or image attachments, and we download those attachments. We open an email only to locate its attachments: we do not store the subject or the text of your emails. We cannot send, delete or modify emails.</li>
<li><b>Google Drive (<code>drive.readonly</code>):</b> we search your Drive for PDFs, spreadsheets, documents and XML files modified this year or last year and download them to check whether they are invoices. We cannot create, modify, move or delete files.</li>
<li><b>Your Google account:</b> we store the email address of the connected account to show it to you in the app.</li></ul>
<p><b>What we use it for.</b> Only for the features you see in the app: we check whether each attachment or file is one of your invoices; those that are not (or are duplicates) are deleted and not downloaded again. For invoices, we keep the file and the data we read from it (supplier, NIF/CIF, date, number, base amount, VAT, IRPF and total) for your review inbox, your lists, tax forms 303 and 130 and the exports.</p>
<p><b>Who we share it with.</b> To read each document we send it to Gemini on Vertex AI (Google Cloud, EU region), which acts as a data processor and does not use your documents to train its models. We do not transfer Google data to anyone else, unless the law requires it or you ask us to.</p>
<p><b>Where and how we protect it.</b> Files and data are stored on Google Cloud in the EU (Madrid). Google access tokens are stored encrypted and are only used by our server to sync. All connections are encrypted (HTTPS).</p>
<p><b>How long, and how to delete it.</b> You can disconnect Google whenever you want in <b>Fuentes → Desconectar Google (Sources → Disconnect Google)</b> (we revoke access and delete the token immediately) or at <a href="https://myaccount.google.com/permissions" target="_blank">myaccount.google.com/permissions</a>. Invoices already imported stay in your account until you close it (we delete them within 30 days) or ask us to delete them by writing to <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>
<ul><li>We do not sell your data or use it for advertising.</li><li>We do not use it to train general-purpose AI models.</li>
<li>No person reads your data except with your consent, for security reasons or when the law requires it.</li></ul>
<p><b>Emails you forward, and Telegram.</b> When you forward an email to your Cuadrano address (or BCC it), we receive it through Cloudflare, extract its attachments and treat them like any other invoice. If you use a Gmail filter, it is Gmail that forwards the emails matching the filter you create, and you can change or delete it whenever you want in Gmail's settings. To turn forwarding on, Gmail sends us a confirmation email: from it we only keep the confirmation code and link to show them to you in Sources, and we never treat it as an invoice. We do not store the full email, its subject or its text, and attachments that are not invoices are deleted. We do the same with the photos and PDFs you send to the Telegram bot. Those invoices may contain data about your clients or suppliers (name, NIF, amounts): we process it only to keep your accounts, on your behalf and as a data processor.</p>
<p><b>Connected mailbox.</b> If you connect your mailbox (Gmail, Outlook, Hotmail, Yahoo or another) with an app password, our server signs in to it by IMAP, always encrypted (SSL), and <b>read-only</b>: it opens your Inbox and Sent folders without being able to delete, move or mark any email as read. The first time it looks at emails since the start of the current year (or of the previous quarter, if that started earlier) and then, every hour, only at new ones. We only download attachments that may be invoices: we keep the invoices and the data we read from them, and attachments that are not invoices are deleted. We do not store the subject or the text of your emails. The app password is stored encrypted, is never shown again and is only used by our server to read your mailbox. You can revoke access whenever you want: <b>Fuentes → Buzón de correo → Desconectar correo (Sources → Mailbox → Disconnect)</b> deletes what we store immediately, and you can also delete the app password at your provider (for Gmail, at <a href="https://myaccount.google.com/apppasswords" target="_blank">myaccount.google.com/apppasswords</a>; for Outlook, at <a href="https://account.microsoft.com/security" target="_blank">account.microsoft.com/security</a>). If access fails three times in a row, we stop trying until you connect again.</p>
<p>Cuadrano's use and transfer to any other app of information received from Google APIs will adhere to the <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank">Google API Services User Data Policy</a>, including the Limited Use requirements.</p>
<h2>9. Your rights</h2><p>In <b>Ajustes (Settings)</b> you can download all your data (including the original files) and delete your account. You can also request access, rectification, erasure, restriction and portability, and object to processing, by writing to <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>. You can also lodge a complaint with the Spanish Data Protection Agency (AEPD, www.aepd.es).</p>
<h2>10. Contact</h2><p>For any privacy question: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>""",
"terms": """<div class="eyebrow">LEGAL</div><h1>Terms of service</h1><p>Last updated: 22 October 2026</p>
""" + _TNOTE + """
<h2>1. The service</h2><p>Cuadrano is provided by <b>Yahya El Hmidi Yousfi</b>, NIF <b>[NIF]</b>, with address in <b>17600 Figueres (Girona), Spain</b>. It collects and reads your invoices and prepares figures to help you with your tax returns. Invoices reach it when you upload them, from your mailbox connected read-only by IMAP (with an app password you can revoke whenever you want) or, on the Pro plan (also during the 14-day trial), from Gmail and Google Drive read-only and via Telegram; the connection with Gmail and Google Drive is, for now, only for the first 100 accounts.</p>
<h2>2. Your account</h2><p>One account covers one business (1 NIF/CIF). Keep your credentials safe. You are responsible for the documents you forward, connect or upload.</p>
<h2>3. Not tax advice</h2><p>Cuadrano is a tool that organises your invoices and prepares a draft of the figures for tax forms 303, 130 and others. It is not tax advice and does not replace an accountant or tax adviser. Always check the figures before filing: Cuadrano does not file anything with the Spanish Tax Agency (Hacienda) on your behalf and does not guarantee that the automatic reading is accurate.</p>
<h2>4. Plans and billing</h2><p>""" + billing("en") + " " + """They renew automatically. Free trial: 14 days of Pro, once per NIF/CIF. A card is required: nothing is charged until day 15, and cancelling before that means no charge. Connecting Gmail, Google Drive and Telegram is Pro-only (including during the 14-day trial); manual upload and email forwarding remain available on the Free plan.</p><p>Withdrawal and refund: if you subscribe to Cuadrano Pro for the first time, you can withdraw and ask for a full refund of that first payment within 14 calendar days of the date it was made, by writing to us from your account's email address; we will refund the amount to the same payment method within 14 days at most and the account will move to the Free plan. Later renewals, monthly or yearly, are not refundable: you can cancel at any time from Settings and you will keep Pro until the end of the period already paid, with no further charges.</p>
<h2>5. Acceptable use</h2><p>Do not misuse the service, do not try to access other users' data and do not upload unlawful content.</p>
<h2>6. Liability</h2><p>Cuadrano is a support tool and does not constitute tax advice. You are the one who reviews and files your tax returns, and you are responsible for them. Cuadrano's liability is limited to the amount you have paid in the 12 months before the event giving rise to it, except in cases of wilful misconduct or gross negligence and without prejudice to your rights under consumer protection law.</p>
<h2>7. Closing your account</h2><p>You can delete your account at any time in <b>Ajustes → Eliminar cuenta (Settings → Delete account)</b>; before that you can download all your data. If you have an active subscription, cancel it first. We may suspend accounts that breach these terms.</p>
<h2>8. Governing law</h2><p>These terms are governed by Spanish law. For any dispute, the parties submit to the courts of Figueres, without prejudice to consumers' right to go to the courts of their place of residence.</p><h2>9. Contact</h2><p><b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b></p>""",
"cookies": """<div class="eyebrow">LEGAL</div><h1>Cookies</h1><p>Cuadrano uses <b>only essential cookies</b>: the ones needed to keep you signed in and make the app work securely. We do not use analytics, advertising or tracking cookies, so we do not ask for cookie consent.</p>
""" + _TNOTE + """
<h2>Essential cookies we use</h2><ul><li><b>Session:</b> keeps your session active while you use the app.</li><li><b>Security:</b> protects against cross-site request forgery.</li></ul>
<p>If we ever add non-essential cookies, we will update this page and ask for your consent first. Questions: <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>.</p>""",
"contact": """<div class="eyebrow">CONTACT</div><h1>Write to us</h1><p>Questions about Cuadrano, your account or your data? Write to us.</p>
<h2>Email</h2><p><b>@@CONTACT@@</b> · we reply within 24 working hours.</p><p><a href="https://mail.google.com/mail/?view=cm&fs=1&to=@@CONTACT@@&su=Cuadrano%20question" target="_blank">Write from Gmail</a> · <a href="mailto:@@CONTACT@@">Use my email app</a></p><h2>Privacy requests</h2><p>For access, deletion or other requests about your data, write to <b><a href="mailto:@@CONTACT@@">@@CONTACT@@</a></b>. See the <a href="@@PRIVACY@@">Privacy policy</a>.</p>
<h2>Company</h2><p>Cuadrano · Yahya El Hmidi Yousfi · NIF [NIF] · 17600 Figueres (Girona), Spain</p>""",
},
}

# ---------- landing copy ----------
SECTIONS = {"es": ("como-funciona", "precios", "preguntas"), "en": ("how-it-works", "pricing", "faq")}
_SVG = ('<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true" focusable="false">{}</svg>')
ICONS = (_SVG.format('<path d="M3 13.5 5.6 5h12.8l2.6 8.5V19H3z"/><path d="M3 13.5h5l1.5 2.5h5l1.5-2.5h5"/>'),
         _SVG.format('<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 8.5h2M9 12h6M9 15.5h6"/>'),
         _SVG.format('<circle cx="12" cy="12" r="9"/><path d="m8.2 12.4 2.6 2.6 5-5.2"/>'))

COPY = {
"es": {
    "home_aria": "Cuadrano, inicio", "nav_aria": "Secciones", "legal_aria": "Legal",
    "nav": ("Cómo funciona", "Precios", "Preguntas"), "signin": "Entrar", "signup": "Crear cuenta", "other": "English", "other_code": "en",
    "eye": "Facturas con IA · para autónomos y empresas",
    "h1": "Tus facturas, <em>cuadradas</em>. Sin perseguir papeles.",
    "lead": "Reenvía tus facturas a Cuadrano con un filtro de Gmail, mándalas por Telegram o súbelas: las lee con IA y te prepara los modelos 303 y 130. Tú solo revisas lo dudoso.",
    "cta": "Crear cuenta gratis", "cta2": "Cómo funciona",
    "trust": ("Datos en la UE", "Reenvío sin dar acceso a tu correo", "Sin tarjeta"),
    "mock": "Bandeja · 3T 2026", "inc": "Ingreso", "exp": "Gasto", "ok": "Aprobada", "rev": "Revisar",
    "rows": (("G", "Luz y Gas Norte", 0, "12 sep", "84,70 €", 1), ("T", "Gasolinera km 12", 0, "9 sep", "52,00 €", 1),
             ("@", "Estudio Ríos SL", 1, "5 sep", "1.210,00 €", 1), ("D", "Papelería Central", 0, "3 sep", "23,95 €", 0)),
    "sum": (("Modelo 303 · IVA", "186,28 €"), ("Modelo 130 · IRPF", "177,40 €")),
    "how_h2": "Del correo al modelo, sin teclear", "how_sub": "Tres pasos y tu trimestre está listo para tu gestor.",
    "steps": (("Conecta tus fuentes", "Un filtro de Gmail que te reenvía solo las facturas, tu buzón (Gmail, Outlook…) en solo lectura, un bot de Telegram para los tickets en papel o subida a mano. Todo llega a una sola bandeja."),
              ("La IA lee cada factura", "Proveedor, NIF/CIF, fecha, base, IVA e IRPF. Si la emites tú, es un ingreso; si la recibes, un gasto. Los duplicados no cuentan dos veces."),
              ("Revisas solo lo dudoso", "Lo seguro se aprueba solo. Cada trimestre tienes las cifras de los modelos 303 y 130 y un CSV para tu gestor.")),
    "price_h2": "Empieza gratis. Mejora cuando lo necesites.", "price_sub": "Sin permanencia: cancela cuando quieras.",
    "per": ("mes", "año"), "or": "o", "forever": "Para siempre", "free_cta": "Empieza gratis", "pro_cta": "Crear cuenta",
    "offer": "Oferta de por vida · primeros {n} usuarios", "and": " y ",
    "note": "Precios con IVA incluido. Los límites son por negocio (1 NIF/CIF por cuenta).",
    "faq_h2": "Preguntas frecuentes", "faq_sub": '¿Otra duda? Escríbenos a <a href="mailto:{c}">{c}</a>.',
    "faq": (("¿Envía algo a Hacienda?", "No. Cuadrano prepara las cifras de los modelos 303 y 130; tú o tu gestor decidís qué presentar y cuándo."),
            ("¿Cuadrano emite facturas?", "No. Recoge, lee y ordena las facturas que ya tienes, las que emites y las que recibes. No es un programa de facturación."),
            ("¿De dónde recoge las facturas?", "De los correos que reenvías a tu dirección de Cuadrano (lo más cómodo es un filtro de Gmail que te reenvía solo las facturas, "
             "sin darnos acceso a tu correo), de las fotos y PDFs que mandas al bot de Telegram, de tu buzón si lo conectas en solo lectura con una contraseña de aplicación (Gmail, Outlook, Yahoo u otro) y de lo que subes a mano. Las primeras 100 cuentas también pueden "
             "conectar Gmail y Google Drive directamente, con acceso de solo lectura."),
            ("¿Qué pasa con mis datos y la IA?", "Tus documentos se guardan y se procesan en la Unión Europea. La IA solo lee los datos de cada factura y no usa tus documentos "
             'para entrenar modelos. No vendemos tus datos. Más en la <a href="{privacy}">política de privacidad</a>.'),
            ("¿Puedo cancelar cuando quiera?", "Sí, desde tu cuenta y en cualquier momento, con efecto al final del periodo ya pagado. El plan Gratis no tiene coste y no pide tarjeta.")),
    "band_h2": "Tu próximo trimestre, ya cuadrado.", "band_p": "Crea tu cuenta gratis en un minuto. Sin tarjeta.",
    "foot": ("Privacidad", "Términos", "Cookies", "Contacto"),
    "theme": ("Tema", "Auto", "Claro", "Oscuro"),
    "nf": ("Esta página no cuadra", "La página que buscas no existe o se ha movido.", "Volver al inicio", "Ver precios"),
},
"en": {
    "home_aria": "Cuadrano, home", "nav_aria": "Sections", "legal_aria": "Legal",
    "nav": ("How it works", "Pricing", "FAQ"), "signin": "Sign in", "signup": "Create account", "other": "Español", "other_code": "es",
    "eye": "Invoices with AI · for freelancers and companies in Spain",
    "h1": "Your invoices, <em>sorted</em>. No more chasing paper.",
    "lead": "Forward your invoices to Cuadrano with a Gmail filter, send them via Telegram or upload them: it reads them with AI and prepares your Modelo 303 and 130. You only review the doubtful ones.",
    "cta": "Create free account", "cta2": "How it works",
    "trust": ("Data in the EU", "Forwarding, no mailbox access", "No card needed"),
    "mock": "Inbox · Q3 2026", "inc": "Income", "exp": "Expense", "ok": "Approved", "rev": "Review",
    "rows": (("G", "Luz y Gas Norte", 0, "12 Sep", "84.70 €", 1), ("T", "Gasolinera km 12", 0, "9 Sep", "52.00 €", 1),
             ("@", "Estudio Ríos SL", 1, "5 Sep", "1,210.00 €", 1), ("D", "Papelería Central", 0, "3 Sep", "23.95 €", 0)),
    "sum": (("Modelo 303 · VAT", "186.28 €"), ("Modelo 130 · income tax", "177.40 €")),
    "how_h2": "From inbox to tax form, without typing", "how_sub": "Three steps and your quarter is ready for your accountant.",
    "steps": (("Connect your sources", "A Gmail filter that forwards only your invoices, your mailbox (Gmail, Outlook…) read-only, a Telegram bot for paper receipts or manual upload. Everything lands in one inbox."),
              ("AI reads every invoice", "Supplier, tax ID, date, base amount, VAT and income-tax withholding. If you issued it, it's income; if you received it, an expense. Duplicates never count twice."),
              ("You only review the doubtful ones", "The safe ones are approved on their own. Every quarter you get the figures for Modelo 303 and 130 and a CSV for your accountant.")),
    "price_h2": "Start free. Upgrade when you need to.", "price_sub": "No lock-in: cancel whenever you want.",
    "per": ("month", "year"), "or": "or", "forever": "Forever", "free_cta": "Start free", "pro_cta": "Create account",
    "offer": "Lifetime offer · first {n} users", "and": " and ",
    "note": "Prices include VAT. Limits are per business (1 NIF/CIF per account).",
    "faq_h2": "Frequently asked questions", "faq_sub": 'Another question? Write to us at <a href="mailto:{c}">{c}</a>.',
    "faq": (("Does it send anything to the Tax Agency?", "No. Cuadrano prepares the figures for Modelo 303 and 130; you or your accountant decide what to file and when."),
            ("Does Cuadrano issue invoices?", "No. It collects, reads and organises the invoices you already have, both the ones you issue and the ones you receive. It is not invoicing software."),
            ("Where does it collect invoices from?", "From the emails you forward to your Cuadrano address (easiest: a Gmail filter that forwards only your invoices, "
             "without giving us access to your mailbox), the photos and PDFs you send to the Telegram bot, your mailbox if you connect it read-only with an app password (Gmail, Outlook, Yahoo or another) and whatever you upload by hand. The first 100 accounts "
             "can also connect Gmail and Google Drive directly, with read-only access."),
            ("What about my data and the AI?", "Your documents are stored and processed in the European Union. The AI only reads the data on each invoice and does not use your documents "
             'to train models. We do not sell your data. More in the <a href="{privacy}">privacy policy</a>.'),
            ("Can I cancel whenever I want?", "Yes, from your account and at any time, effective at the end of the period already paid. The Free plan has no cost and needs no card.")),
    "band_h2": "Your next quarter, sorted.", "band_p": "Create your free account in a minute. No card needed.",
    "foot": ("Privacy", "Terms", "Cookies", "Contact"),
    "theme": ("Theme", "Auto", "Light", "Dark"),
    "nf": ("This page doesn't add up", "The page you're looking for doesn't exist or has moved.", "Back to home", "See pricing"),
},
}

# ---------- links ----------
WEB_PATH = {"index": ("/", "/en/"), "privacy": ("/privacidad", "/en/privacy"), "terms": ("/terminos", "/en/terms"),
            "cookies": ("/cookies", "/en/cookies"), "404": ("/", "/en/")}


def _sections(L: dict, lang: str, pre: str) -> dict:
    for k, s in zip(("how", "pricing", "faq"), SECTIONS[lang]):
        L[k] = f"{pre}#{s}"
    return L


def web_links(lang: str, page: str = "index") -> dict:
    """Links of the static cuadrano.com (page: index, privacy, terms, cookies or 404)."""
    i = int(lang == "en")
    q = "&amp;lang=en" if i else ""
    L = {"home": WEB_PATH["index"][i], "privacy": WEB_PATH["privacy"][i], "terms": WEB_PATH["terms"][i], "cookies": WEB_PATH["cookies"][i],
         "contact": "mailto:" + CONTACT, "login": f"{APP}/?page=login{q}", "register": f"{APP}/?page=register{q}", "switch": WEB_PATH[page][1 - i]}
    return _sections(L, lang, "" if page == "index" else L["home"])


def app_links(lang: str, page: str = "home") -> dict:
    """Links of the logged-out pages of the app (page: home or a public page key). Every link carries the language,
    because a plain link reloads the page and starts a new Streamlit session."""
    en = lang == "en"
    q = "&amp;lang=en" if en else ""
    L = {k: f"?page={k}{q}" for k in ("home", "privacy", "terms", "cookies", "contact", "login", "register")}
    L["switch"] = f"?page={page}&amp;lang={'es' if en else 'en'}"
    return _sections(L, lang, "" if page == "home" else L["home"])


def self_target(s: str) -> str:
    """In-app links must open in the same tab (Streamlit opens markdown links in a new one)."""
    return re.sub(r'<a (?![^>]*\btarget=)([^>]*?)href="([?#][^"]*)"', r'<a \1href="\2" target="_self"', s)


# ---------- markup ----------
def logo(s: int = 26) -> str:
    return (f'<svg width="{s}" height="{s}" viewBox="0 0 32 32" aria-hidden="true" focusable="false"><rect x="1.75" y="1.75" width="28.5" height="28.5" rx="7" fill="none" style="stroke:var(--green)" stroke-width="3.5"/>'
            '<rect x="8" y="8" width="7" height="7" rx="1.6" style="fill:var(--green)"/><rect x="17" y="8" width="7" height="7" rx="1.6" style="fill:var(--tile)"/>'
            '<rect x="8" y="17" width="7" height="7" rx="1.6" style="fill:var(--tile)"/><rect x="17" y="17" width="7" height="7" rx="1.6" style="fill:var(--green)"/></svg>')


def _header(c: dict, L: dict) -> str:
    nav = "".join(f'<a href="{L[k]}">{n}</a>' for k, n in zip(("how", "pricing", "faq"), c["nav"]))
    o = c["other_code"]
    return (f'<div class="cqs-head" role="banner"><div class="cqs-wrap cqs-nav"><a class="cqs-logo" href="{L["home"]}" aria-label="{c["home_aria"]}">{logo()}Cuadrano</a>'
            f'<nav class="cqs-links" aria-label="{c["nav_aria"]}">{nav}</nav><div class="cqs-act">'
            f'<a class="cqs-lang" href="{L["switch"]}" hreflang="{o}" lang="{o}" title="{c["other"]}">{o.upper()}</a>'
            f'<a class="cqs-in" href="{L["login"]}">{c["signin"]}</a><a class="cqs-btn" href="{L["register"]}">{c["signup"]}</a></div></div></div>')


def _footer(c: dict, L: dict, extra: str = "") -> str:
    o = c["other_code"]
    links = "".join(f'<a href="{L[k]}">{n}</a>' for k, n in zip(("privacy", "terms", "cookies", "contact"), c["foot"]))
    return (f'<div class="cqs-foot" role="contentinfo"><div class="cqs-wrap cqs-foot-in"><div>© {date.today().year} Cuadrano</div>'
            f'<nav aria-label="{c["legal_aria"]}">{links}<a href="{L["switch"]}" hreflang="{o}" lang="{o}">{c["other"]}</a></nav>{extra}</div></div>')


def theme_toggle(lang: str) -> str:
    """Auto / light / dark buttons for the static site's footer (the app has its own corner pill)."""
    label, *names = COPY[lang]["theme"]
    return (f'<div class="cqs-theme" role="group" aria-label="{label}">' +
            "".join(f'<button type="button" data-t="{t}">{n}</button>' for t, n in zip(("auto", "light", "dark"), names)) + "</div>")


def _left(lang: str, n: int) -> str:
    if lang == "en":
        return "1 spot left" if n == 1 else f"{n} spots left"
    return "Queda 1 plaza" if n == 1 else f"Quedan {n} plazas"


def _pricing(lang: str, c: dict, L: dict, left: int | None) -> str:
    """Free and Pro cards plus a one-line Premium teaser. left: early-bird spots left (None = offer without a count, 0 = standard prices)."""
    m, y = c["per"]
    feats = lambda name: "".join(f"<li>{html.escape(x)}</li>" for x in plan_features(lang, name))
    free = (f'<div class="cqs-plan"><div class="cqs-pn">{plan_name(lang, "Free")}</div><div class="cqs-price">{_plan("Free")[1]} €<small>/{m}</small></div>'
            f'<div class="cqs-alt">{c["forever"]}</div><ul>{feats("Free")}</ul><a class="cqs-btn2" href="{L["register"]}">{c["free_cta"]}</a></div>')
    if left is None or left > 0:
        offer = c["offer"].format(n=EARLY_TOTAL) + (f" · {_left(lang, left)}" if left else "")
        price = (f'<div class="cqs-price"><s>{STD[0]} €</s> {EARLY[0]} €<small>/{m}</small></div><div class="cqs-alt">{c["or"]} <s>{STD[1]} €</s> {EARLY[1]} €/{y}</div>'
                 f'<div class="cqs-offer">{offer}</div>')
    else:
        price = f'<div class="cqs-price">{STD[0]} €<small>/{m}</small></div><div class="cqs-alt">{c["or"]} {STD[1]} €/{y}</div>'
    pro = (f'<div class="cqs-plan cqs-hi"><div class="cqs-pn">Pro<span class="cqs-pill">{plan_badge(lang, "Pro")}</span></div>{price}'
           f'<ul>{feats("Pro")}</ul><a class="cqs-btn" href="{L["register"]}">{c["pro_cta"]}</a></div>')
    items = [x[0].lower() + x[1:] for x in plan_features(lang, "Premium")[1:]]   # drop "Todo lo de Pro"
    soon = (f'<p class="cqs-soon"><span class="cqs-pill cqs-amber">{plan_badge(lang, "Premium")}</span><b>Premium</b> · {_plan("Premium")[1]} €/{m}: '
            f'{", ".join(items[:-1])}{c["and"]}{items[-1]}.</p>')
    return (f'<section class="cqs-sec" id="{SECTIONS[lang][1]}"><p class="cqs-eye">{c["nav"][1]}</p><h2>{c["price_h2"]}</h2><p class="cqs-sub">{c["price_sub"]}</p>'
            f'<div class="cqs-plans">{free}{pro}</div>{soon}<p class="cqs-note">{c["note"]}</p></section>')


def landing_html(lang: str, L: dict, left: int | None = None, foot_extra: str = "") -> str:
    """The home page: hero with a product mockup, three steps, pricing, FAQ and a closing call to action."""
    c = COPY[lang]
    rows = "".join(
        f'<div class="cqs-row"><span class="cqs-src">{src}</span><div class="cqs-who"><b>{who}</b><small>'
        + (f'<span class="cqs-inc">{c["inc"]}</span>' if inc else c["exp"]) + f' · {day}</small></div><span class="cqs-amt">{amt}</span>'
        + (f'<span class="cqs-st cqs-ok">✓ {c["ok"]}</span>' if ok else f'<span class="cqs-st cqs-rev">{c["rev"]}</span>') + "</div>"
        for src, who, inc, day, amt, ok in c["rows"])
    msum = "".join(f"<div><small>{a}</small><b>{b}</b></div>" for a, b in c["sum"])
    trust = "".join(f"<li>{x}</li>" for x in c["trust"])
    hero = (f'<section class="cqs-hero"><div><p class="cqs-eye">{c["eye"]}</p><h1>{c["h1"]}</h1><p class="cqs-lead">{c["lead"]}</p>'
            f'<div class="cqs-cta"><a class="cqs-btn cqs-lg" href="{L["register"]}">{c["cta"]}</a><a class="cqs-btn2 cqs-lg" href="{L["how"]}">{c["cta2"]}</a></div>'
            f'<ul class="cqs-trust">{trust}</ul></div><div class="cqs-mock" aria-hidden="true"><div class="cqs-mtop"><span>{c["mock"]}</span><span><i></i><i></i><i></i></span></div>'
            f'{rows}<div class="cqs-msum">{msum}</div></div></section>')
    steps = "".join(f'<li><div class="cqs-stop"><span class="cqs-ic">{ICONS[i]}</span><span class="cqs-n">0{i + 1}</span></div><h3>{t}</h3><p>{d}</p></li>'
                    for i, (t, d) in enumerate(c["steps"]))
    how = (f'<section class="cqs-sec" id="{SECTIONS[lang][0]}"><p class="cqs-eye">{c["nav"][0]}</p><h2>{c["how_h2"]}</h2><p class="cqs-sub">{c["how_sub"]}</p>'
           f'<ol class="cqs-steps">{steps}</ol></section>')
    faq = "".join(f"<details><summary>{q}</summary><p>{a.format(privacy=L['privacy'])}</p></details>" for q, a in c["faq"])
    faq = (f'<section class="cqs-sec" id="{SECTIONS[lang][2]}"><div class="cqs-faqg"><div><p class="cqs-eye">{c["nav"][2]}</p><h2>{c["faq_h2"]}</h2>'
           f'<p class="cqs-sub">{c["faq_sub"].format(c=CONTACT)}</p></div><div class="cqs-faq">{faq}</div></div></section>')
    band = (f'<div class="cqs-band"><div><h2>{c["band_h2"]}</h2><p>{c["band_p"]}</p></div>'
            f'<a class="cqs-btn cqs-lg" href="{L["register"]}">{c["cta"]}</a></div>')
    return ('<div class="cqs">' + _header(c, L) + '<div class="cqs-wrap" role="main">' + hero + how + _pricing(lang, c, L, left) + faq + band
            + "</div>" + _footer(c, L, foot_extra) + "</div>")


def page_body(lang: str, key: str, L: dict) -> str:
    return PAGES[lang][key].replace("@@CONTACT@@", CONTACT).replace("@@PRIVACY@@", L["privacy"])


def legal_html(lang: str, key: str, L: dict, foot_extra: str = "") -> str:
    """A legal or contact page (key from PAGES) with the site header and footer."""
    c = COPY[lang]
    return ('<div class="cqs">' + _header(c, L) + f'<div class="cqs-wrap" role="main"><article class="cqs-doc">{page_body(lang, key, L)}</article></div>'
            + _footer(c, L, foot_extra) + "</div>")


def notfound_html(lang: str, L: dict, foot_extra: str = "") -> str:
    c = COPY[lang]
    t, p, home, prices = c["nf"]
    return ('<div class="cqs">' + _header(c, L) + f'<div class="cqs-wrap cqs-nf" role="main"><div class="cqs-big">404</div><h1>{t}</h1><p>{p}</p>'
            f'<div class="cqs-cta"><a class="cqs-btn cqs-lg" href="{L["home"]}">{home}</a><a class="cqs-btn2 cqs-lg" href="{L["pricing"]}">{prices}</a></div></div>'
            + _footer(c, L, foot_extra) + "</div>")


# Auth error messages (core/auth.py, ui/auth_pages.py) in English.
ERR_EN = {
    "La contraseña debe tener al menos 10 caracteres, con letras y números.": "The password must be at least 10 characters long, with letters and numbers.",
    "Esa contraseña es demasiado fácil de adivinar.": "That password is too easy to guess.",
    "email y contraseña obligatorios": "Email and password are required.",
    "El correo electrónico no es válido.": "The email address is not valid.",
    "Usa un correo real: no admitimos direcciones temporales.": "Use a real email address: we don't accept temporary ones.",
    "Ese NIF/CIF no es válido (revisa la letra o el dígito de control).": "That NIF/CIF is not valid (check the letter or the check digit).",
    "Demasiados registros desde esta conexión. Inténtalo dentro de una hora.": "Too many sign-ups from this connection. Try again in an hour.",
    "email ya registrado": "That email is already registered.",
    "NIF ya registrado": "That NIF/CIF is already registered.",
    "Pide un código nuevo.": "Request a new code.",
    "El código ha caducado. Pide uno nuevo.": "The code has expired. Request a new one.",
    "Código incorrecto.": "Incorrect code.",
    "Para crear la cuenta tienes que aceptar las Condiciones y la Política de privacidad.": "To create the account you need to accept the Terms and the Privacy policy.",
    "Correo o contraseña incorrectos.": "Incorrect email or password.",
    "Demasiados intentos. Vuelve a iniciar sesión.": "Too many attempts. Sign in again.",
}


def err(lang: str, msg: str) -> str:
    return ERR_EN.get(str(msg), str(msg)) if lang == "en" else str(msg)


# ---------- styles: plain CSS for cuadrano.com; app_css() scopes it for Streamlit ----------
CSS = """.cqs{color:var(--ink);font:400 16px/1.6 'IBM Plex Sans',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;-webkit-font-smoothing:antialiased;text-align:left}
.cqs *{box-sizing:border-box}
:where(.cqs) p,:where(.cqs) li{margin:0;padding:0;color:inherit;font-size:inherit;line-height:inherit}
:where(.cqs) ul,:where(.cqs) ol{margin:0;padding:0}
.cqs h1,.cqs h2,.cqs h3{margin:0;padding:0;color:var(--ink);font-family:inherit;font-weight:600;letter-spacing:-.02em;scroll-margin-top:16px}
.cqs a:focus-visible,.cqs summary:focus-visible,.cqs button:focus-visible{outline:2px solid var(--green);outline-offset:2px;border-radius:4px}
.cqs-wrap{max-width:1120px;margin:0 auto;padding:0 24px}
.cqs-head{border-bottom:1px solid var(--line)}
.cqs-nav{display:flex;align-items:center;gap:36px;height:68px}
.cqs-logo{display:inline-flex;align-items:center;gap:10px;color:var(--ink);text-decoration:none;font-weight:600;font-size:19px;letter-spacing:-.015em}
.cqs-links{display:flex;gap:28px}
.cqs-links a{color:var(--muted);text-decoration:none;font-size:14.5px}
.cqs-links a:hover{color:var(--ink)}
.cqs-act{display:flex;align-items:center;gap:20px;margin-left:auto}
.cqs-lang{font:500 12px/1 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.06em;color:var(--muted);text-decoration:none;border:1px solid var(--line2);border-radius:6px;padding:6px 7px}
.cqs-lang:hover{color:var(--ink);border-color:var(--ink)}
.cqs-in{color:var(--ink);text-decoration:none;font-size:14.5px;font-weight:500}
.cqs-in:hover{color:var(--green)}
.cqs-btn,.cqs-btn2{display:inline-flex;align-items:center;justify-content:center;height:40px;padding:0 16px;border-radius:9px;font-size:14.5px;font-weight:500;line-height:1;text-decoration:none;white-space:nowrap;transition:background-color .15s,border-color .15s}
.cqs-btn{background:var(--green-bg);color:#fff;border:1px solid var(--green-bg)}
.cqs-btn:hover{background:#0B5A42;border-color:#0B5A42;color:#fff}
.cqs-btn2{background:var(--card);color:var(--ink);border:1px solid var(--line2)}
.cqs-btn2:hover{border-color:var(--ink);color:var(--ink)}
.cqs-lg{height:48px;padding:0 22px;font-size:15.5px}
.cqs-eye{font:500 12px/1.4 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.08em;text-transform:uppercase;color:var(--green)}
.cqs-hero{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);gap:64px;align-items:center;padding:80px 0 88px}
.cqs-hero h1{font-size:clamp(38px,5.2vw,60px);line-height:1.04;margin:16px 0 22px}
.cqs h1 em{font-style:normal;color:var(--green)}
.cqs-lead{font-size:18.5px;line-height:1.6;color:var(--muted);max-width:540px}
.cqs-cta{display:flex;flex-wrap:wrap;gap:12px;margin-top:32px}
.cqs-trust{list-style:none;display:flex;flex-wrap:wrap;gap:8px 22px;margin-top:24px;font-size:13.5px;color:var(--muted)}
.cqs-trust li{display:flex;align-items:center;gap:8px}
.cqs-trust li:before{content:"";width:6px;height:6px;border-radius:2px;background:var(--green)}
.cqs-mock{background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;box-shadow:0 1px 2px rgba(20,32,28,.05),0 30px 60px -30px var(--lift)}
.cqs-mtop{display:flex;justify-content:space-between;align-items:center;padding:14px 20px;border-bottom:1px solid var(--line);font:500 12px/1.4 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.04em;color:var(--muted)}
.cqs-mtop i{display:inline-block;width:8px;height:8px;margin-left:5px;border-radius:50%;background:var(--line)}
.cqs-row{display:grid;grid-template-columns:32px minmax(0,1fr) auto auto;align-items:center;gap:14px;padding:14px 20px;border-bottom:1px solid var(--line)}
.cqs-src{width:32px;height:32px;border-radius:9px;background:var(--soft-green);color:var(--green);font:600 13px/32px 'IBM Plex Mono',ui-monospace,monospace;text-align:center}
.cqs-who b{display:block;font-size:14.5px;font-weight:500;line-height:1.3;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cqs-who small{display:block;font-size:12.5px;line-height:1.4;color:var(--muted)}
.cqs-inc{color:var(--green);font-weight:500}
.cqs-amt{font:500 14px/1 'IBM Plex Mono',ui-monospace,monospace;color:var(--ink)}
.cqs-st{font-size:12px;font-weight:500;line-height:1;border-radius:999px;padding:5px 9px;white-space:nowrap}
.cqs-ok{background:var(--soft-green);color:var(--green)}
.cqs-rev{background:var(--soft-amber);color:var(--amber)}
.cqs-msum{display:grid;grid-template-columns:1fr 1fr;background:var(--bg)}
.cqs-msum div{padding:16px 20px}
.cqs-msum div+div{border-left:1px solid var(--line)}
.cqs-msum small{display:block;font-size:12px;color:var(--muted)}
.cqs-msum b{font:600 19px/1.3 'IBM Plex Mono',ui-monospace,monospace;color:var(--ink)}
.cqs-sec{padding:88px 0;border-top:1px solid var(--line)}
.cqs h2{font-size:clamp(28px,3.4vw,38px);line-height:1.15;margin-top:12px;max-width:640px}
.cqs-sub{font-size:17px;color:var(--muted);margin-top:14px;max-width:600px}
.cqs-sub a,.cqs-faq a,.cqs-doc a{color:var(--green)}
.cqs-steps{list-style:none;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px;margin-top:44px}
.cqs-steps li{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:28px}
.cqs-stop{display:flex;justify-content:space-between;align-items:center;margin-bottom:20px}
.cqs-ic{display:flex;align-items:center;justify-content:center;width:44px;height:44px;border-radius:12px;background:var(--soft-green);color:var(--green)}
.cqs-n{font:500 12px/1 'IBM Plex Mono',ui-monospace,monospace;color:var(--muted)}
.cqs-steps h3{font-size:18px;line-height:1.3;letter-spacing:-.01em;margin-bottom:8px}
.cqs-steps p{font-size:15px;color:var(--muted)}
.cqs-plans{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin-top:44px;max-width:820px}
.cqs-plan{display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:30px}
.cqs-plan.cqs-hi{border:2px solid var(--green);padding:29px;box-shadow:0 30px 60px -34px var(--lift)}
.cqs-pn{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:18px;font-weight:600}
.cqs-pill{display:inline-block;font-size:12px;font-weight:500;line-height:1;border-radius:999px;padding:5px 10px;background:var(--soft-green);color:var(--green);white-space:nowrap}
.cqs-amber{background:var(--soft-amber);color:var(--amber)}
.cqs-price{font-size:42px;font-weight:600;letter-spacing:-.02em;line-height:1.1;margin-top:16px}
.cqs-price small{font-size:15px;font-weight:400;letter-spacing:0;color:var(--muted)}
.cqs-price s{font-size:22px;font-weight:400;color:var(--muted)}
.cqs-alt{font-size:14px;color:var(--muted);margin-top:6px}
.cqs-offer{font-size:13px;font-weight:500;color:var(--green);margin-top:10px}
.cqs-plan ul{list-style:none;flex:1;margin:24px 0 28px}
.cqs-plan li{position:relative;padding:8px 0 8px 28px;font-size:15px;border-top:1px solid var(--line)}
.cqs-plan li:before{content:"";position:absolute;left:4px;top:15px;width:10px;height:5px;border-left:2px solid var(--green);border-bottom:2px solid var(--green);transform:rotate(-45deg)}
.cqs-plan .cqs-btn,.cqs-plan .cqs-btn2{width:100%;height:46px}
.cqs-soon{margin-top:24px;max-width:820px;font-size:14.5px;color:var(--muted)}
.cqs-soon .cqs-pill{vertical-align:1px;margin-right:10px}
.cqs-soon b{color:var(--ink);font-weight:600}
.cqs-note{margin-top:8px;font-size:13px;color:var(--muted)}
.cqs-faqg{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr);gap:56px;align-items:start}
.cqs-faq{border-top:1px solid var(--line)}
.cqs-faq details{border:0;border-bottom:1px solid var(--line);border-radius:0;background:none;margin:0;padding:0}
.cqs-faq summary{display:flex;justify-content:space-between;align-items:center;gap:20px;padding:20px 0;cursor:pointer;list-style:none;font-size:16.5px;font-weight:500;color:var(--ink)}
.cqs-faq summary::-webkit-details-marker{display:none}
.cqs-faq summary:after{content:"+";flex:none;font:400 22px/1 'IBM Plex Mono',ui-monospace,monospace;color:var(--green)}
.cqs-faq details[open] summary:after{content:"−"}
.cqs-faq details p{padding:0 40px 22px 0;color:var(--muted)}
.cqs-band{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:24px 40px;margin:0 0 88px;padding:48px 52px;border-radius:20px;background:var(--green-bg);color:#fff}
.cqs-band h2{color:#fff;margin:0}
.cqs-band p{color:#CFE3DA;margin-top:8px;font-size:16.5px}
.cqs-band .cqs-btn{background:#fff;border-color:#fff;color:#0F6B4F}
.cqs-band .cqs-btn:hover{background:#E2F1EA;border-color:#E2F1EA;color:#0F6B4F}
.cqs-foot{border-top:1px solid var(--line);padding:28px 0 44px;font-size:14px;color:var(--muted)}
.cqs-foot-in{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:14px 28px}
.cqs-foot nav{display:flex;flex-wrap:wrap;gap:8px 22px}
.cqs-foot a{color:var(--muted);text-decoration:none}
.cqs-foot a:hover{color:var(--ink)}
.cqs-doc{max-width:760px;margin:0 auto;padding:64px 0 80px}
.cqs-doc .eyebrow{font:500 12px/1.4 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.08em;color:var(--green)}
.cqs-doc h1{font-size:clamp(32px,4.4vw,44px);line-height:1.1;margin:12px 0 12px}
.cqs-doc h2{font-size:20px;line-height:1.3;letter-spacing:-.01em;margin:40px 0 12px;max-width:none}
.cqs-doc p,.cqs-doc li{color:var(--body);font-size:16px;line-height:1.7}
.cqs-doc p{margin:0 0 14px}
.cqs-doc ul{padding-left:22px;margin:0 0 14px}
.cqs-doc li{margin:0 0 8px}
.cqs-doc b{color:var(--ink);font-weight:600}
.cqs-doc code{font:13px 'IBM Plex Mono',ui-monospace,monospace;background:var(--soft-green);color:var(--ink);padding:1px 5px;border-radius:4px}
.cqs-doc .cqs-tnote{background:var(--soft-amber);color:var(--ink);border-radius:10px;padding:12px 16px;font-size:14px;margin:18px 0 8px}
.cqs-nf{text-align:center;padding:104px 24px 96px}
.cqs-big{font:600 80px/1 'IBM Plex Mono',ui-monospace,monospace;color:var(--green)}
.cqs-nf h1{font-size:clamp(30px,4.4vw,42px);margin:20px 0 12px}
.cqs-nf p{color:var(--muted)}
.cqs-nf .cqs-cta{justify-content:center}
@media(max-width:900px){.cqs-links{display:none}.cqs-hero{grid-template-columns:minmax(0,1fr);gap:44px;padding:48px 0 64px}.cqs-steps{grid-template-columns:minmax(0,1fr)}.cqs-faqg{grid-template-columns:minmax(0,1fr);gap:24px}.cqs-sec{padding:64px 0}}
@media(max-width:700px){.cqs-plans{grid-template-columns:minmax(0,1fr)}.cqs-band{padding:36px 28px;margin-bottom:64px}}
@media(max-width:520px){.cqs-wrap{padding:0 16px}.cqs-head .cqs-btn{display:none}.cqs-act{gap:16px}.cqs-row{padding:12px 14px;gap:10px}.cqs-msum div{padding:14px}.cqs-doc{padding:40px 0 56px}.cqs-faq details p{padding-right:0}.cqs-hero .cqs-cta a{flex:1 1 auto}}"""

# App only: the page behind the site, and the pilot bar as a full-width strip like on cuadrano.com.
_APP_EXTRA = """.stApp{background:var(--bg)}
.block-container{padding:0;max-width:none}
.pilotbar{margin:0;border:0;border-bottom:1px solid var(--line);border-radius:0}
.cqs [data-testid="stHeaderActionElements"]{display:none}"""


def _important(body: str) -> str:
    decls = [d.strip() for d in body.split(";") if d.strip()]
    return ";".join(d if d.endswith("!important") else d + "!important" for d in decls)


def app_css() -> str:
    """CSS for Streamlit: every selector under #root (Streamlit's root div) and every declaration !important, so the
    site looks the same inside the app whatever ui/styles.py sets for headings, paragraphs and links."""
    return re.sub(r"([^{}]+)\{([^{}]*)\}",
                  lambda m: ",".join("#root " + s.strip() for s in m.group(1).split(",")) + "{" + _important(m.group(2)) + "}",
                  CSS + "\n" + _APP_EXTRA)
