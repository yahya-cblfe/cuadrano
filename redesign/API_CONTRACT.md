# Cuadrano API contract (v1) — what the Python backend must expose

Base URL: `https://api.cuadrano.com/v1` (env `NEXT_PUBLIC_API_BASE`). JSON in/out, amounts as numbers in EUR (2 decimals), dates `YYYY-MM-DD`.
Modes: the app reads `NEXT_PUBLIC_API_MODE` (`mock` | `live`) and `NEXT_PUBLIC_API_URL`.
Auth: email + password (PBKDF2) or Google OpenID; HttpOnly secure session cookie set on `.cuadrano.com`; CORS must allow `https://app.cuadrano.com` with credentials.
Types: see `app/lib/types.ts`. Typed client stub: `app/lib/api.ts`. Today the app renders `app/lib/mock.ts` (example data only).

| Method | Path | Body / query | Returns | Notes |
|---|---|---|---|---|
| POST | /auth/register | `{name, email, password}` | `{ok}` + session cookie | Password ≥ 10 chars with letters and numbers; hash PBKDF2 server-side. 409 `email_taken` |
| POST | /auth/login | `{email, password}` | `{ok}` + session cookie | 401 `invalid_credentials` (generic message, rate-limited) |
| POST | /auth/logout | — | 204 | Clears cookie |
| POST | /auth/password/forgot | `{email}` | `{ok}` always | Emails a link to `https://app.cuadrano.com/restablecer?token=…` (1 h, single use) |
| POST | /auth/password/reset | `{token, password}` | `{ok}` | 400 `invalid_token`; invalidates other sessions |
| GET | /auth/google/start?next= | — | 302 → Google | Scopes **openid email profile only**; state + PKCE |
| GET | /auth/google/callback | — | 302 → app `next`, sets cookie | Links to an existing account by verified email |
| GET | /me | — | `Account` | incl. `forwardingAddress`, `founder`, `authProviders` |
| PATCH | /me | `{name?, nif?, vatRegime?}` | `Account` | Onboarding step 1 |
| DELETE | /me | — | 204 | Deletes account + documents |
| GET | /me/export | — | zip | "Descargar mis datos" (RGPD) |
| GET | /summary?year&q | — | `Summary` | `setAside = vatDue + irpfDue` — the one number |
| GET | /invoices | `status, kind, from, to, q, cursor` | `{items: Invoice[], next?}` | `status=por_revisar` = Bandeja de revisión |
| GET | /invoices/{id} | — | `Invoice` | `reason` explains why it needs review |
| GET | /invoices/{id}/file | — | PDF/image | for the review preview |
| PATCH | /invoices/{id} | partial `Invoice` | `Invoice` | Edit fields |
| POST | /invoices/{id}/confirm | optional corrections | `Invoice` | Enter key in review |
| POST | /invoices/{id}/discard | — | `Invoice` | "No es factura" |
| POST | /invoices/{id}/restore | — | `Invoice` | Undo toast |
| POST | /invoices/upload | multipart `files[]` | `{items}` | "+ Subir" |
| GET | /sources | — | `Source[]` | IMAP, reenvío, Telegram, subida |
| POST | /sources/imap/test | `{host, port, user, password}` | `{ok, found, folders}` | Dry run; never store on test |
| POST | /sources/imap | `{host, port, user, password, folders}` | `Source` | Scans Inbox + Sent; password encrypted at rest, never returned |
| POST | /sources/{id}/sync | — | `{jobId}` | |
| GET | /jobs/{jobId} | — | `{state, found}` | Onboarding live counter |
| PATCH | /sources/{id} | `{active}` | `Source` | |
| DELETE | /sources/{id} | — | 204 | |
| GET | /sources/google/connect | — | 302 → Google | Founder beta only (403 otherwise). Read-only Gmail + Drive scopes, separate from login |
| GET | /sources/google/callback | — | 302 → /ajustes#fuentes | Creates/refreshes `Source{type:"google", expiresAt, needsReconnect}` |
| POST | /sources/telegram/link | — | `{url, code}` | Deep link to bot |
| GET | /taxes?year&q | — | `TaxModel[]` (303, 130) | Box numbers + labels as AEAT |
| POST | /taxes/{model}/filed | `{year, q, filed}` | `TaxModel` | |
| GET | /taxes/set-aside | — | `{quarters: SetAsideQuarter[]}` | Pro. 403 `plan_required` on Gratis. Current quarter, plus the previous one while its filing window is still open |
| PUT | /taxes/set-aside | `{year, q, amount}` | `SetAsideQuarter` | Pro. `amount` ≥ 0, rounded to 2 decimals |
| GET | /taxes/deadlines | — | `{next: Deadline \| null}` | Pro. The nearest filing deadline still open (303/130/390 or 347) |
| GET | /exports?year&q&format=csv\|xlsx\|zip\|pdf | — | file | For the gestor |
| GET | /public/founder-offer | — | `{taken, total}` | Public, cacheable; drives "1/100 plazas ocupadas" |
| POST | /billing/checkout | `{plan:"pro", period:"mes"\|"año"}` | `{url}` | Stripe |
| POST | /billing/portal | — | `{url}` | Stripe portal |

Summary also returns `today` (server date, Europe/Madrid). Source type `google` = Gmail/Drive beta.

### Apartar para impuestos, plazos y «este mes no hay»

Amounts are EUR with 2 decimals. Dates are `YYYY-MM-DD`. `today` and `daysLeft` use Europe/Madrid. Pro only (trial counts): Gratis gets 403 `{error:{code:"plan_required", message_es}}`, the same error as the other Pro routes.

`SetAsideQuarter`:

```json
{"year":2026,"q":1,"deadline":"2026-04-20","m303":210.0,"m130":200.0,"total":410.0,"setAside":100.0,"estimated":true,"invoices":4,"toReview":1}
```

- `deadline` follows `ui.data.plazo`: the 20th of the month after the quarter, the 30th of January for 4T, moved to Monday when that day is a weekend.
- `m303` is the Modelo 303 result for that quarter (may be negative). `0` when the account is VAT-exempt.
- `m130` is the Modelo 130 payment for that quarter (`≥ 0`). `0` when 130 does not apply (a sociedad).
- `total` is what to set aside: `max(m303, 0) + m130`, rounded to 2 decimals. A 303 refund does not reduce it.
- `setAside` is the amount the account has marked (`PUT`). `0` until they do.
- `estimated` is true only for the quarter still in progress.
- `invoices` counts ingreso, gasto and por revisar rows in that quarter.
- `toReview` is invoices in that quarter still waiting for review. The app shows «aprox.» when it is `> 0`.

`GET /taxes/set-aside` returns the quarter in progress and, while its filing window is still open (`deadline >= today`), the previous one. In January that is 4T of last year and 1T. The previous quarter comes first.

`PUT /taxes/set-aside` with `{year, q, amount}` stores `amount` for that account and quarter (upsert) and returns the same `SetAsideQuarter`. `amount` must be `≥ 0`; it is rounded to 2 decimals. `year` is 2000–2100 and `q` is 1–4.

`Deadline`:

```json
{"date":"2026-01-30","year":2025,"q":4,"daysLeft":10,"models":[{"model":"303","label":"Modelo 303 · IVA","status":"missing","amount":210.0,"missing":{"toReview":2,"noNif":1}}]}
```

`GET /taxes/deadlines` returns `{next: Deadline | null}`. `next` is the nearest deadline that is today or still ahead.

- `model` is `"303"`, `"130"`, `"390"` or `"347"`.
- `label` is `Modelo 303 · IVA`, `Modelo 130 · IRPF`, `Modelo 390 · resumen anual de IVA` or `Modelo 347 · operaciones con terceros`.
- `status` is `"ready"` when both missing counts are 0, otherwise `"missing"`.
- `amount` for 303, 130 and 390 is that model's result in EUR (303 and 390 may be negative). For 347 it is the sum in EUR of operations with third parties above 3,005.06 € (sales + purchases). It is not a tax to pay; `0` means there is nothing to declare.
- `missing.toReview` is invoices still to review in the period (the quarter; the whole year for 390 and 347).
- `missing.noNif` is approved expenses in that period with no supplier NIF.
- `q` is 1–4 for a quarterly deadline. It is `null` when `next` is only the 347.
- `year` is the quarter's year for 303/130. 390 is filed with 4T, so it shares that year and `q: 4`. For 347, `year` is the calendar year being declared.
- `daysLeft` is calendar days until `date` (`0` on the day).

Which deadline: the sooner of the open 303/130 filing (`ui.data.filing_deadline` / `plazo`) and modelo 347. 390 is included only on the 4T deadline (30 January, or Monday if that day is a weekend), together with 303 and 130. 347 is due on the last day of February of the following year (AEAT publishes it as “durante el mes de febrero”); a Saturday or Sunday moves it to Monday, the same rule as `ui.data.plazo`. National holidays are not shifted: `plazo` does not shift them either. A VAT-exempt account has no 303 and no 390. A sociedad has no 130. If no model applies, `next` is `null`.

`POST /reminders/{key}/dismiss` body `{period, action}` returns `{ok: true}`. `action` is `have_it`, `ignore` or `none_this_period`. `none_this_period` («Este mes no hay») hides that reminder for that period only; the next period shows again. `have_it` and `ignore` stay as they are.

### Bank statement and collections (Pro, trial included; no AI)

The statement file is read, matched and discarded; it is never stored. The only thing persisted is which issued invoices are paid (table `cobros`: `cliente_id`, `factura_id`, `fecha`, `origen` = `extracto` | `manual`). Plan Gratis gets `403 plan_required` on all four routes. IBANs and card numbers in any returned text are masked to the last 4 digits (`ES·· ···· 1332`, `···· 7710`). Files up to 5 MB (`413 too_large`).

`POST /bank/preview` (multipart, field `files`: one `.csv`/`.txt`, `.xlsx` or Norma 43 `.n43`/`.aeb`/`.q43`) returns
`{format: "csv"|"xlsx"|"norma43", columns: string[], rows: number, account4: string, sample: string[][] /* first 5 rows */, mapping: {fecha, concepto, importe, contraparte: number|null}}`.
The header row is the first one with a «fecha»-like title (banks put the holder and account above it). `mapping` is a guess by column title. Unreadable or unsupported file: `400 bank_unreadable`.

`POST /bank/match` (multipart: `files` + text field `mapping` = JSON `{fecha, concepto, importe, contraparte?}` with column indexes; ignored for Norma 43) returns
`{account4, movements, from, to, matched, autoPaid, chargesWithoutInvoice: BankCharge[], unpaidIssued: Collection[]}`.
- `BankCharge` = `{date, concept, counterparty, amount /* negative */, possibleDuplicate, hint?}`.
- Charge ↔ expense: same total (±0,01 €) and dates within ±10 days. Credit ↔ issued invoice: same total, paid from 10 days before to 180 days after the invoice date. A counterparty/concept that contains the invoice's name breaks ties.
- `possibleDuplicate: true` when a movement fits more than one invoice or one invoice fits more than one movement; `hint` names the closest invoice («Se parece a la factura SF-1182 del 14/11»).
- When exactly one credit fits exactly one issued invoice, that invoice is marked paid (`origen: extracto`, date of the movement). `autoPaid` counts the new ones.
- Bad `mapping` (unknown key, non-integer, out of range): `400 invalid_mapping`. Missing fecha or importe: `400 bank_unreadable`.

`GET /collections` returns `{items: Collection[], pendingTotal, overdueCount, overdueTotal}` for issued invoices (`ingreso`), pending first (most overdue first), then paid.
`Collection` = `{id, number, client, total, date, status: "paid"|"pending", dueDate /* date + 30 days */, daysOverdue, possibleDuplicate?, paidAt?, paidSource?: "extracto"|"manual", reminder? /* only when pending */}`.
`reminder` is a fixed, polite Spanish text signed with the account name. It never says the invoice is attached (the user sends it from their own mail).

`POST /invoices/{id}/paid` body `{paid: boolean}` marks an issued invoice paid (`origen: manual`, today) or pending again. Returns `{id, status}`. Not an issued invoice: `400 not_issued`; `paid` not a boolean: `400 invalid_paid`.

No magic link and no Microsoft login.

Errors: `{error: {code, message_es}}` with proper HTTP status; `message_es` is shown to the user verbatim.
