# Cuadrano como app: instalar y publicar en tiendas

La app (redesign/app) es una **PWA**: `public/manifest.webmanifest` + `public/sw.js` + `/instalar`. Sin tiendas ya se
instala desde el navegador. Las tiendas son un paso aparte que hace Yahya (cuentas, pagos y envíos son suyos).

## 1. Instalar sin tienda (ya funciona al desplegar app.cuadrano.com)
- **Linux / Windows / Mac:** Chrome, Chromium o Edge → app.cuadrano.com → icono «Instalar» en la barra de direcciones
  (o https://app.cuadrano.com/instalar). Firefox no instala PWAs en Linux.
  - Linux sin Chrome: `sudo snap install chromium` (pide tu contraseña porque instala para todo el sistema).
- **Android:** Chrome → «Instalar». Instalada, aparece en el menú **Compartir** de cualquier app (PDF, fotos).
- **iPhone/iPad:** Safari → Compartir → «Añadir a pantalla de inicio». (iOS no tiene «Compartir con» para PWAs.)
- Atajos (mantener pulsado el icono): «Hacer foto» y «Por revisar».

## 2. Microsoft Store (Windows) — recomendado primero, es casi gratis
1. Desplegar app.cuadrano.com con el manifest y el service worker (esta rama).
2. https://www.pwabuilder.com → URL `https://app.cuadrano.com` → «Package for stores» → **Windows**.
3. Cuenta de desarrollador en **Microsoft Partner Center** (individual). Comprueba allí el coste actual del alta.
4. En Partner Center: reservar el nombre «Cuadrano», subir el `.msixbundle` que da PWABuilder, capturas y la
   política de privacidad (`https://cuadrano.com/privacidad`).
5. Cuando esté publicada, añadir el botón «Microsoft Store» en la sección App de cuadrano.com (hoy: «Instalar»).

## 3. Google Play (Android)
1. PWABuilder → **Android** (Trusted Web Activity). Guarda bien la clave de firma que genera.
2. Publicar `https://app.cuadrano.com/.well-known/assetlinks.json` con la huella SHA-256 que da PWABuilder
   (sin él, la app enseña la barra del navegador).
3. Cuenta de Google Play Console (pago único) y ficha de la app.
4. Ojo: Google Play pide su sistema de pagos para suscripciones digitales compradas **dentro** de la app. Lo más simple:
   que la app de Play no venda (Pro se contrata en la web). Revisar las normas vigentes antes de enviar.

## 4. App Store (iPhone) — más adelante
- Apple suele rechazar una app que solo envuelve una web (guía 4.2). Hace falta algo nativo: extensión «Compartir»,
  avisos de plazos, cámara. Opción: Capacitor sobre esta misma app.
- Cuenta Apple Developer (anual). Mismas reglas de pagos dentro de la app: revisar las vigentes (UE: DMA).

## Comprobar antes de enviar a una tienda
- Lighthouse (Chrome DevTools) → «Installable» en verde, y `chrome://serviceworker-internals` muestra `sw.js` activo.
- `/compartir` (Android instalada): compartir un PDF desde Gmail → aparece «Subiendo la factura…».
