/* Cuadrano: service worker de la app instalable (PWA).
   - Lo estático de Next (/_next/static, con hash en el nombre): de la caché primero, así abre al instante.
   - Las páginas: de la red primero; sin conexión, la última que se vio.
   - La API (api.cuadrano.com) y todo lo de otros dominios: nunca pasa por aquí (siempre red, con cookies).
   - «Compartir con Cuadrano» (Android): el POST multipart de /compartir se guarda en una caché aparte y la página
     /compartir lo sube con la sesión del usuario. */
const VERSION = "cuadrano-v1";
const ESTATICO = VERSION + "-estatico";
const PAGINAS = VERSION + "-paginas";
const COMPARTIDO = "cuadrano-compartido";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith("cuadrano-v") && !k.startsWith(VERSION)) await caches.delete(k);
    await self.clients.claim();
  })());
});

async function compartir(req) {
  const datos = await req.formData();
  const c = await caches.open(COMPARTIDO);
  for (const k of await c.keys()) await c.delete(k);   // solo lo último que se compartió
  let n = 0;
  for (const f of datos.getAll("files")) {
    if (!(f instanceof File) || !f.size) continue;
    await c.put(new Request(`/compartido/${n}`), new Response(f, { headers: { "Content-Type": f.type || "application/octet-stream", "X-Nombre": encodeURIComponent(f.name || `archivo-${n}`) } }));
    n++;
  }
  return Response.redirect(`/compartir?n=${n}`, 303);
}

self.addEventListener("fetch", (e) => {
  const req = e.request, url = new URL(req.url);
  if (url.origin !== self.location.origin) return;   // API y fuentes: el navegador, como siempre
  if (req.method === "POST" && url.pathname === "/compartir") { e.respondWith(compartir(req)); return; }
  if (req.method !== "GET") return;
  if (url.pathname.startsWith("/_next/static/") || /\.(png|svg|ico|webmanifest)$/.test(url.pathname)) {
    e.respondWith((async () => {
      const c = await caches.open(ESTATICO);
      const hit = await c.match(req);
      if (hit) return hit;
      const r = await fetch(req);
      if (r.ok) c.put(req, r.clone());
      return r;
    })());
    return;
  }
  if (req.mode === "navigate") {
    e.respondWith((async () => {
      const c = await caches.open(PAGINAS);
      try {
        const r = await fetch(req);
        if (r.ok) c.put(req, r.clone());
        return r;
      } catch {
        return (await c.match(req, { ignoreSearch: true })) || (await c.match("/", { ignoreSearch: true })) || Response.error();
      }
    })());
  }
});
