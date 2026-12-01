# Marketing · Cuadrano

Piezas de los puntos 10 y 11 del backlog (`docs/briefs/grok_backlog.md`, Growth). Rama `grok/marketing-assets`. No está en `main`. Nada desplegado.

Base: `main` en `c97c4b39`. Look blanco y negro, marca de `redesign/brand` (el cuadrado partido), tipografía Inter como la app. Los textos salen de `landing/` (precios y frases) y de las condiciones publicadas.

## Qué hay

| Archivo | Uso |
|---|---|
| `posts/post-cuadradas-claro.png` | Post 1080×1080. Fondo blanco. |
| `posts/post-cuadradas-oscuro.png` | El mismo post, fondo negro. Elegir uno. |
| `posts/post-pasos.png` | Post 1080×1080. Conecta / clasifica / revisa. |
| `posts/post-precio.png` | Post 1080×1080. Gratis 0 € y Pro 9 €. |
| `posts/story-cuadradas.png` | Historia 1080×1920. |
| `covers/cover-facebook.png` | Portada de página 1640×624. |
| `covers/cover-instagram.png` | Cuadrado 1080×1080. Instagram no tiene portada de página: vale como primera pieza del perfil. La historia es la pieza vertical. |
| `features/feature-gmail.png` | Gmail (solo lectura o reenvío) → bandeja. |
| `features/feature-telegram.png` | Foto por Telegram → factura. Plan Pro. |
| `features/feature-apartar.png` | Cifra de lo que apartar (IVA + IRPF). |
| `video/guion.md` | Guion de 26 s, voz y rótulos. |
| `video/demo-horizontal.mp4` | 1920×1080, 26 s, sin audio. |
| `video/demo-vertical.mp4` | 1080×1920, 26 s, sin audio. |
| `video/planos/` | Los cinco planos de cada corte, por si hay que recortar. |

## De dónde salen las pantallas

Solo del modo demostración (`?demo=pro`, `NEXT_PUBLIC_API_MODE=mock`) de esta misma `main`. Ninguna cuenta real. Cada pieza que enseña cifras lo dice: «datos de ejemplo» o «modo demostración».

No se usó la tarjeta «Gmail y Drive (beta)» del demo: en esa pantalla pide volver a conectar. En su lugar está el buzón de Gmail en solo lectura y el reenvío, que es lo que la landing describe.

## Lo que estas piezas no dicen

- Ningún número de clientes, ni testimonios, ni «el más elegido».
- No prometen presentar a Hacienda ni emitir facturas.
- El 390 y el 347 no se anuncian aquí. La landing los deja en Premium (próximamente, 29 €/mes). La app de `main`, en el demo Pro, sí los calcula. Hasta que eso coincida, no van en un anuncio.
- Gmail, Drive y Telegram son del plan Pro (también en la prueba de 14 días). Gmail y Drive directos, solo las primeras 100 cuentas.
- Precios, tal cual la landing, IVA incluido: Gratis 0 €. Pro 9 €/mes o 90 €/año (antes 12 € / 120 €), oferta de por vida para los primeros 100. Premium 29 €/mes, próximamente. No se usa el 290 €/año de las condiciones: no está en la landing.
