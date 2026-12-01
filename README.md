# Cuadrano

Invoice intake and IVA records for Spanish freelancers (autónomos) and small businesses. Invoices arrive by themselves from Gmail, Google Drive, Outlook/IMAP mailboxes, a forwarding address or a Telegram bot. Cuadrano reads each document, separates real invoices from quotes, delivery notes and newsletters, extracts the issuer, NIF/CIF, dates, base, IVA per rate, IRPF and total, classifies it as income or expense, catches duplicates, and sends anything doubtful to a review queue. The user and their accountant get a clean ledger with IVA per invoice and per quarter, exportable to CSV, Excel or a zip of PDFs.

> Figures shown in the app are estimates to help the user and their accountant. Cuadrano does not file anything with the tax agency.

## Easy way to see it

**Live product: https://cuadrano.com** (Spanish).

![Cuadrano tour: landing, dashboard, review queue](docs/screenshots/tour.gif)

| Live landing (cuadrano.com) | Dashboard (example data) | Review queue (example data) |
|---|---|---|
| ![](docs/screenshots/live-cuadrano-com.png) | ![](redesign/shots/dashboard-dark.png) | ![](redesign/shots/review-dark.png) |

The dashboard and review screenshots come from the web app's built-in demo mode, which uses fictional data.

## Architecture

```mermaid
flowchart LR
    subgraph Sources["Invoice sources"]
        Gmail["Gmail / Drive<br/>(OAuth)"]
        IMAP["Outlook / IMAP"]
        Fwd["Forwarding address<br/>(Cloudflare Email Worker)"]
        TG["Telegram bot<br/>(photo or PDF)"]
        Up["Upload / PWA share"]
    end

    Sources --> Sync["integrations/<br/>sync_server.py · google_sync · telegram_bot"]
    Sync --> Pre["core/prefiltro<br/>cheap pre-filter:<br/>is it an invoice?"]
    Pre --> Read["core/formatos + motor<br/>PDF text, OCR, spreadsheets, e-invoices,<br/>VeriFactu/TicketBAI QR"]
    Read --> LLM["core/llm<br/>local Ollama or Gemini (Vertex AI, EU)"]
    LLM --> Rules["core/motor · reglas<br/>NIF checksums, printed totals,<br/>base + IVA − IRPF = total,<br/>credit notes, learned rules"]
    Rules --> DB[("PostgreSQL (prod)<br/>SQLite (local)")]
    DB --> API["api/ (Starlette)<br/>/v1 invoices, sources, account,<br/>quarterly figures, exports, billing"]
    API --> Web["Next.js PWA<br/>(redesign/app)"]
    API --> Stripe["Stripe billing"]
    CF["Cloudflare Worker<br/>cuadrano.com routing"] --> API
    Sched["Cloud Scheduler"] --> Sync
```

Main design points:

- **Never trust a single reading.** Printed totals, NIF/CIF check digits, IVA arithmetic and a second reading must agree before an invoice is accepted without review. A wrong total that slips through silently is treated as the worst outcome.
- **Not everything in an inbox is an invoice.** A cheap pre-filter and a "not an invoice" classifier (quotes, delivery notes, proformas, payment receipts, newsletters) keep AI costs per user low and keep junk out of the ledger.
- **Learns from corrections.** Category and income/expense corrections become per-supplier rules.
- **Privacy and security.** Google tokens and IMAP app passwords are encrypted at rest (Fernet), passwords are hashed with PBKDF2-SHA256 (600k iterations), API rate limits, strict origin checks, zip-bomb and file-type guards, EU hosting.

## Stack

Python 3 · Starlette/Uvicorn API · PostgreSQL (Neon) or SQLite · pdfplumber, pypdfium2, Pillow, zxing-cpp · Ollama or Gemini on Vertex AI (EU) · Google APIs, Microsoft Graph/IMAP, python-telegram-bot · Stripe · Next.js 15 static PWA · Google Cloud Run + Cloud Scheduler + Cloud Storage · Cloudflare Workers and Email Routing · `unittest` (738 tests).

## Repository layout

| Path | What it is |
|---|---|
| `core/` | Reading engine: formats, OCR, LLM client, rules, NIF validation, duplicates, quarterly figures, auth, storage |
| `api/` | REST API v1 used by the web app |
| `integrations/` | Gmail/Drive sync, IMAP, Telegram bot, inbound email worker, sync server |
| `redesign/` | Next.js PWA, static landing, brand assets and the demo-mode screenshots in `redesign/shots/` |
| `deploy/` | Cloud Run and Cloudflare deployment notes and worker |
| `tests/` | 738 unit and integration tests (fictional data) |
| `tools/` | Benchmarks and regression tools |
| `LEEME.md` | Original developer README in Spanish |

## Setup (local)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # placeholders only; empty DATABASE_URL = local SQLite
DATABASE_URL= .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

The web app: `cd redesign/app && npm install && npm run build:mock` builds the demo-mode PWA with example data.

## What is not in this repo

This is a sanitized copy of the private development repository, without its git history. Left out: the database, `datos/`, OAuth credentials and tokens, `.env`, early prototype notebooks built on real invoices, internal agent briefs and marketing material. Personal and client identifiers that appeared in tests were replaced with synthetic ones (valid checksums, invented people and companies); the test suite passes unchanged on the sanitized copy. Stripe price IDs, the cloud project ID and service hostnames are placeholders. Large public companies' CIFs (telecoms, utilities, Amazon) are kept because the supplier-recognition rules use them.
