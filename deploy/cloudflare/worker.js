// cuadrano-proxy: landing on apex, app on app.cuadrano.com, security headers on both.
const ORIGIN = "cuadrano-web-xxxxxxxxxx.europe-southwest1.run.app";
// API v1 (api/, app nueva): mismo proxy, pero sin tocar Origin (la API lo usa contra CSRF) ni el cuerpo de las respuestas.
const API_ORIGIN = "cuadrano-api-xxxxxxxxxx.europe-southwest1.run.app";
// Spanish pages at the root, English under /en/ (built by tools/build_landing.py).
const CLEAN = { "/": "/index.html", "/privacidad": "/privacidad.html", "/terminos": "/terminos.html", "/cookies": "/cookies.html",
  "/modelo-303-autonomos": "/modelo-303-autonomos.html", "/modelo-130-autonomos": "/modelo-130-autonomos.html", "/como-organizar-facturas-autonomo": "/como-organizar-facturas-autonomo.html",
  "/herramientas": "/herramientas/index.html", "/herramientas/": "/herramientas/index.html",
  "/herramientas/calculadora-modelo-303-130": "/herramientas/calculadora-modelo-303-130.html",
  "/en/": "/en/index.html", "/en/privacy": "/en/privacy.html", "/en/terms": "/en/terms.html", "/en/cookies": "/en/cookies.html" };
const TO_CLEAN = { "/index.html": "/", "/privacidad.html": "/privacidad", "/terminos.html": "/terminos", "/cookies.html": "/cookies", "/modelo-303-autonomos.html": "/modelo-303-autonomos", "/modelo-130-autonomos.html": "/modelo-130-autonomos", "/como-organizar-facturas-autonomo.html": "/como-organizar-facturas-autonomo", "/herramientas/calculadora-modelo-303-130.html": "/herramientas/calculadora-modelo-303-130", "/herramientas/index.html": "/herramientas",
  "/en": "/en/", "/en/index.html": "/en/", "/en/privacy.html": "/en/privacy", "/en/terms.html": "/en/terms", "/en/cookies.html": "/en/cookies" };
const ICONS = ["/favicon.png", "/favicon.ico", "/favicon.svg", "/apple-touch-icon.png"];

const BASE_SEC = {
  "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
  "X-Content-Type-Options": "nosniff",
  "Referrer-Policy": "strict-origin-when-cross-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
};
const APP_SEC = { ...BASE_SEC, "X-Frame-Options": "SAMEORIGIN",
  "Content-Security-Policy": "frame-ancestors 'self'; base-uri 'self'; object-src 'none'" };
const LANDING_SEC = { ...BASE_SEC, "X-Frame-Options": "DENY",
  "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self' https://cloudflareinsights.com https://app.cuadrano.com https://api.cuadrano.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'" };

function withHeaders(res, extra) {
  if (res.status === 101 || res.webSocket) return res;   // websockets untouched
  const r = new Response(res.body, res);
  for (const [k, v] of Object.entries(extra)) r.headers.set(k, v);
  return r;
}
function asset(env, req, path) {
  const u = new URL(req.url); u.pathname = path;
  return env.ASSETS.fetch(new Request(u.toString(), { method: req.method, headers: req.headers }));
}
function redirect(url, path) { url.pathname = path; return Response.redirect(url.toString(), 301); }

async function api(req, url, env) {
  const host = url.hostname;
  url.hostname = API_ORIGIN; url.protocol = "https:"; url.port = "";
  const h = new Headers(req.headers); h.set("Host", API_ORIGIN); h.set("X-Forwarded-Host", host);
  // La API solo atiende lo que trae este secreto (API_PROXY_SECRET, wrangler secret): su URL *.run.app rechaza el resto.
  // La IP del cliente va aparte y la API solo la cree con el secreto (los límites de intentos van por IP).
  h.delete("X-Cuadrano-Proxy"); h.delete("X-Cuadrano-Client-IP");
  if (env.API_PROXY_SECRET) h.set("X-Cuadrano-Proxy", env.API_PROXY_SECRET);
  const ip = req.headers.get("CF-Connecting-IP"); if (ip) h.set("X-Cuadrano-Client-IP", ip);
  return fetch(new Request(url.toString(), { method: req.method, headers: h, body: req.body, redirect: "manual" }));
}

async function app(req, env, url) {
  const p = url.pathname, host = url.hostname;
  if (ICONS.includes(p)) return asset(env, req, p);
  url.hostname = ORIGIN; url.protocol = "https:"; url.port = "";
  const h = new Headers(req.headers);
  h.set("Host", ORIGIN); if (h.has("Origin")) h.set("Origin", "https://" + ORIGIN); h.set("X-Forwarded-Host", host);
  const res = await fetch(new Request(url.toString(), { method: req.method, headers: h, body: req.body, redirect: "manual" }));
  if (res.status === 101 || !(res.headers.get("content-type") || "").includes("text/html")) return res;
  return new HTMLRewriter()
    .on("title", { element(e) { e.setInnerContent("Cuadrano"); } })
    .on('link[rel~="icon"]', { element(e) { e.setAttribute("href", "/favicon.png?v=c1"); e.setAttribute("type", "image/png"); } })
    .transform(res);
}

async function landing(req, env, url) {
  const p = url.pathname;
  if (TO_CLEAN[p]) return redirect(url, TO_CLEAN[p]);
  if (CLEAN[p]) return asset(env, req, CLEAN[p]);
  const res = await env.ASSETS.fetch(req);
  if (res.status !== 404) return res;
  const nf = await asset(env, req, p.startsWith("/en/") ? "/en/404.html" : "/404.html");
  return new Response(nf.body, { status: 404, headers: nf.headers });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.hostname === "www.cuadrano.com") { url.hostname = "cuadrano.com"; return withHeaders(Response.redirect(url.toString(), 301), BASE_SEC); }
    if (url.hostname === "app.cuadrano.com") return withHeaders(await app(req, env, url), APP_SEC);
    if (url.hostname === "api.cuadrano.com") return withHeaders(await api(req, url, env), BASE_SEC);
    return withHeaders(await landing(req, env, url), LANDING_SEC);
  },
};
