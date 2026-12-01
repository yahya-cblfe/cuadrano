# Deploying the Cuadrano redesign (Cloudflare Pages) — NOT deployed yet

Nothing here has been deployed. Do these steps only when Yahya decides to go live.

## 0. Git hygiene (before anything reaches main)
- Commit this folder as `redesign/` **only on a `redesign` branch** of facturas-app. Never commit it directly to `main`.
- Before merging to `main`, add `redesign/` to `.dockerignore`, so the Streamlit Docker image doesn't pick up the Next.js app, node_modules or screenshots. Also keep `redesign/app/node_modules`, `redesign/app/.next` and `redesign/app/out` in `.gitignore`.

## Legal pages are generated, never hand-edited
- `privacidad.html`, `terminos.html` and `cookies.html` come from `ui/site.py` (the live legal source). Run `python3 tools/build_legal.py <path>/ui/site.py`, or `./build.sh <path>/ui/site.py`.
- The script also syncs the footer contact (`CONTACT` in site.py) on every landing page and rewrites `sitemap.xml`.
- `legal-src/site.py` here is a read-only snapshot copied on 22 Oct 2026. Inside the repo, point the script at `../ui/site.py` instead.

## 1. Landing → cuadrano.com
- Project: `landing/` (pure static, no build). Config: `landing/wrangler.toml`, headers: `landing/_headers`.
- `npx wrangler pages deploy landing --project-name cuadrano-landing` (first run creates the project).
- Add custom domain `cuadrano.com` (+ `www` redirect) in Pages → Custom domains.
- Clean URLs: Pages serves `/privacidad` → `privacidad.html`, unknown paths → `404.html`.

## 2. App → app.cuadrano.com
- `cd app && npm ci && npm run build:live` with `NEXT_PUBLIC_API_URL=https://api.cuadrano.com/v1` → `app/out/`.
- `npx wrangler pages deploy out --project-name cuadrano-app` (from `app/`). Or connect the Git repo in Pages: build command `npm run build:live`, output `out`, root `app`, env vars `NEXT_PUBLIC_API_MODE=live`, `NEXT_PUBLIC_API_URL`.
- Custom domain `app.cuadrano.com`. `public/_headers` is copied into `out/`.
- Preview builds can use `npm run build:mock` (shows the "Datos de ejemplo" strip).

## 3. Before switching DNS
- Backend at `api.cuadrano.com` must implement API_CONTRACT.md, set the session cookie with `Domain=.cuadrano.com; Secure; HttpOnly; SameSite=Lax`, and CORS `Access-Control-Allow-Origin: https://app.cuadrano.com` + `Allow-Credentials: true`.
- If the API URL differs, update `connect-src`, `frame-src` and `form-action` in `app/public/_headers`.
- CSP keeps `'unsafe-inline'` for scripts because Next static export and the theme bootstrap use inline scripts. Hardening later: hash-based CSP.
- HSTS has `preload`; only submit to hstspreload.org once every subdomain is HTTPS.
- Google OAuth: authorised redirect URI `https://api.cuadrano.com/v1/auth/google/callback` (login: openid email profile) and a separate client/consent for the Gmail/Drive beta (`/sources/google/callback`, read-only scopes; testing mode → 7-day tokens).
- Keep the old Streamlit app reachable on another hostname until pilot users are migrated.
