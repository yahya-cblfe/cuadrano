# Cuadrano redesign (local only — not deployed)
- `brand/` monochrome logo (2×2 grid, one filled square): SVG black/white, favicon.svg (auto dark), ico + png 32/180/512 light & dark.
- `landing/` static cuadrano.com (index, privacidad, terminos, 404, robots, sitemap). Same Spanish copy/prices as the live landing; new B&W styles, Inter. Clean URLs via Workers Static Assets (`wrangler.toml.example`).
- `app/` Next.js 15 static export (`npm run build` → `app/out/`), 4 sections + entrar/registro. Example data in `app/lib/mock.ts`; API stub in `app/lib/api.ts`; contract in `API_CONTRACT.md`.
- Preview: `python3 serve.py landing 8081` and `python3 serve.py app/out 8082`. Screenshots: `python3 shots.py` → `shots/`.

## Phase 2
- `NEXT_PUBLIC_API_MODE=mock|live` + `NEXT_PUBLIC_API_URL` (see `app/.env.example`); `npm run build:mock` / `npm run build:live`.
- All screens load via `app/lib/api.ts` with loading / error (`{error:{message_es}}`) / empty states.
- Auth: email + password, Google (openid email profile), forgot/reset (`/recuperar`, `/restablecer?token=`).
- Cloudflare Pages: `landing/wrangler.toml`, `app/wrangler.toml`, `_headers` (CSP, HSTS, frame-ancestors none). See DEPLOY.md.
