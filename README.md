# FinPilot AI

**Autonomous AI Finance Controller** — a hackathon MVP for payment reconciliation, cash-flow intelligence, transaction anomaly monitoring and an evidence-based financial copilot.

> Demo mode uses synthetic transactions. It does not represent a real business, Razorpay account or bank balance.

## What's implemented

- Responsive SaaS dashboard with revenue, payment-health and insight views.
- FastAPI backend with SQLAlchemy persistence.
- 90-day synthetic demo dataset with deliberate reconciliation edge cases.
- Payment/order/settlement/refund reconciliation with explicit explanations.
- Transparent cash-flow net-movement estimate based on recorded settlements minus recorded expenses.
- Hybrid anomaly detection using explicit financial rules plus Isolation Forest when there are at least 30 captured transactions; alerts remain investigation signals, not fraud verdicts.
- Natural-language finance copilot with evidence-based local fallback; optional OpenAI-compatible model for explanation.
- Financial summary CSV export and transaction CSV import template.
- Razorpay test/live credential status, server-side payment sync and HMAC-SHA256 webhook verification.
- Webhook idempotency and basic API tests.

## Architecture

```text
React + TypeScript + Tailwind + Recharts
              |
              | HTTP / JSON
              v
       FastAPI application
        |     |       |
        |     |       +---- Optional LLM provider
        |     +------------ Razorpay Payments API / Webhooks
        |
        +------------------ SQLAlchemy
                              |
                         PostgreSQL
                         (SQLite local default)
```

## Run locally (without Docker)

Requirements: Python 3.11+ and Node.js 20+.

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp ../.env.example .env          # edit values only when needed
uvicorn app.main:app --reload --port 8000
```

The backend creates its local SQLite database and loads demo data automatically on first startup when `DEMO_MODE=true`.

API health: <http://localhost:8000/health>  
Interactive API docs: <http://localhost:8000/docs>

### 2. Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>.

The frontend expects the API at `http://localhost:8000` by default. Set `VITE_API_BASE_URL` before building if your API uses another address.

## Run with Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8080>. API docs are at <http://localhost:8000/docs>.

The Compose setup uses PostgreSQL. It creates a local development database with a sample-only password; replace it before any shared or deployed environment.

## Razorpay test-mode integration

1. Generate Razorpay **Test Mode** API credentials in the Razorpay dashboard.
2. Add `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` to `backend/.env` for local backend runs, or to the root `.env` for Docker Compose.
3. Restart the backend and open **Integrations → Razorpay → Sync payments**.
4. Configure a webhook endpoint pointing to `/api/webhooks/razorpay` and set `RAZORPAY_WEBHOOK_SECRET` to the webhook secret configured for that endpoint.

The payment sync imports the available payments collection. This MVP does not yet sync orders, refunds, settlement or bank-statement records from Razorpay; those sources require separate API permissions/endpoints and dedicated adapters. FinPilot does not fabricate missing records. Never use live keys for the hackathon demo. Keep all secrets on the server.

## Optional AI provider

The local copilot works without an AI key and uses deterministic backend calculations. To enable LLM-assisted explanations, configure:

```env
AI_API_KEY=your_provider_key
AI_BASE_URL=https://api.openai.com/v1
AI_MODEL=gpt-4o-mini
```

The AI layer receives a bounded financial context assembled by the backend. Financial totals and forecasts are calculated by Python, not by the language model. If the provider is unavailable, the local copilot fallback remains available.

## CSV import format

Use **Transactions → CSV template**. Required columns: `payment_id`, `amount_paise`, `status`. Optional columns: `order_id`, `customer`, `currency`, `method`, `created_at`.

Money must be stored as integer paise. For example, ₹1,250.00 is `125000`.

## API endpoints

| Area | Endpoint | Purpose |
|---|---|---|
| Health | `GET /health` | Service health |
| Dashboard | `GET /api/dashboard/summary` | Financial metrics |
| Dashboard | `GET /api/dashboard/analytics` | Monthly revenue and payment states |
| Transactions | `GET /api/transactions` | Search/filter payment records |
| Reconciliation | `POST /api/reconciliation/run` | Run reconciliation |
| Reconciliation | `GET /api/reconciliation/results` | Detailed matching outcomes |
| Cash flow | `GET /api/cashflow/forecast?days=30` | Net-movement estimate |
| Risk | `GET /api/anomalies` | Detected anomaly signals |
| Insights | `GET /api/insights` | Prioritised business insights |
| Copilot | `POST /api/ai/chat` | Ask a financial question |
| Reports | `GET /api/reports/summary.csv` | Download summary |
| Imports | `POST /api/imports/transactions.csv` | Import transactions CSV |
| Razorpay | `POST /api/integrations/razorpay/sync` | Sync available payment records |
| Webhooks | `POST /api/webhooks/razorpay` | Verify and receive Razorpay webhooks |
| Demo | `POST /api/demo/reset` | Reset synthetic sample data |

## Tests

```bash
cd backend
PYTHONPATH=. pytest -q
```

## Current prototype limitations

- This is a hackathon MVP, not a certified accounting system or production-ready multi-tenant SaaS.
- Authentication, granular roles, secrets encryption, full audit workflow, and business-level tenant isolation need to be added before real customer use.
- Cash-flow projection is a transparent baseline using a 30-day average; it is not a trained forecasting model and does not know the opening bank balance.
- Anomaly detection uses rules and an unsupervised Isolation Forest baseline; it is not trained on labelled fraud outcomes and must not be used as an automated fraud decision.
- Razorpay payment collection sync is implemented. Order, refund, settlement and bank-statement synchronisation adapters are not included in this MVP.
- The PDF reporting export and scheduled reports are planned; the current downloadable report is CSV.

## Security notes

- Never commit `.env` files, API keys, webhook secrets or personal customer data.
- Do not expose Razorpay secrets in browser code.
- Verify webhook signatures against the exact raw request body before parsing or acting on the payload.
- Treat anomaly flags as prompts for review, not as proof of fraud.
- This prototype never triggers refunds, transfers or other movement of funds.


## Push this project to your GitHub repository

This download includes the initialized local Git repository on branch `main`. The connected GitHub integration can read `SohamXrt/finpilot-ai`, but its write requests are currently rejected with HTTP 403. Push from your own computer using your GitHub login:

```bash
# From the extracted finpilot-ai directory
git remote add origin https://github.com/SohamXrt/finpilot-ai.git
git push -u origin main
```

If `origin` already exists, update it instead:

```bash
git remote set-url origin https://github.com/SohamXrt/finpilot-ai.git
git push -u origin main
```

If Git asks for authentication, use GitHub CLI (`gh auth login`) or your normal Git Credential Manager browser flow. GitHub account passwords are not accepted as HTTPS Git passwords. Do not paste access tokens or secrets into chat.
