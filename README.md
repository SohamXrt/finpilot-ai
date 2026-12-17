# FinPilot AI

**Autonomous Financial Reconciliation & Settlement Intelligence Agent** — a Razorpay AI Buildathon Track 04 prototype that closes one finance-operations loop across payments, orders, settlements and bank credits.

FinPilot is designed to do more than display financial charts. It matches independent records, measures how well the matcher performed on a labelled synthetic benchmark, refuses ambiguous matches, explains exceptions with evidence, records human review and exports a financial close report.

> Demo mode uses synthetic data. It is not a live Razorpay account, actual merchant ledger, or bank balance.

## What is implemented

- Responsive React + TypeScript dashboard.
- FastAPI backend and SQLAlchemy persistence.
- Deterministic 500-payment benchmark with separate hidden ground-truth labels.
- Four-source reconciliation: payments, orders, settlement report and bank statement credits.
- Exact UTR matching; unique exact amount/date fallback only where neither source has a UTR.
- Duplicate payment, duplicate bank reference, missing source and amount discrepancy detection.
- Batch match rate, labelled measured accuracy, matched precision, false-match count and measured throughput.
- Explicit exception queue; ambiguous rows are never auto-selected.
- Evidence-based investigation endpoint with optional LLM explanation and deterministic fallback.
- Human review decisions and persisted review history.
- Downloadable reconciliation close CSV.
- CSV imports for payments, orders, settlements and bank statement credits.
- Cash-flow net-movement estimate, transaction anomaly signals and a finance copilot.
- Razorpay payment collection sync and verified/idempotent webhooks.

## Architecture

```text
Payments CSV / Razorpay API ─┐
Orders CSV ──────────────────┤
Settlement CSV ──────────────┼──> FastAPI normalisation + SQLAlchemy
Bank statement CSV ─────────┘              |
                                           v
                                  Deterministic matcher
                                           |
                         ┌─────────────────┴─────────────────┐
                         v                                   v
                 Verified matches                    Exception queue
                         |                                   |
                         |                         Evidence-based investigator
                         |                         (LLM optional; abstains)
                         └─────────────────┬─────────────────┘
                                           v
                                Human review + audit history
                                           |
                                           v
                                  Measured close report
```

See [`docs/architecture.md`](docs/architecture.md) for the matching policy, benchmark mix, metric formulas, evidence model and API details. Concrete failure modes and fixes are documented in [`docs/engineering-notes.md`](docs/engineering-notes.md).

## Benchmark and evaluation

The demo generator creates **500 payment cases** across the following known outcomes:

| Expected outcome | Cases |
|---|---:|
| Fully matched | 390 |
| Payment/order amount mismatch | 20 |
| Missing order | 15 |
| Settlement pending | 15 |
| Bank credit missing | 15 |
| Bank amount mismatch | 15 |
| Ambiguous bank reference | 10 |
| Duplicate payment reference | 10 |
| Failed/authorised (excluded) | 10 |
| **Total** | **500** |

The batch runner processes payment, order, settlement and bank-credit source rows. It compares output classifications with hidden labels only after the matcher has made its decision. Source provenance is tracked independently for each ledger; if any source is imported or Razorpay-connected, the batch is marked mixed and benchmark accuracy/precision are withheld. A settlement with a UTR can only match a bank credit with the same UTR; amount/date fallback is used only when neither side has a UTR.

**Observed result for the deterministic seed in the current build:** 1,925 source rows processed (500 payments, 480 orders, 475 settlements and 470 bank credits); 390 of 490 captured payments auto-matched (**79.59% match rate**); 500/500 payment labels classified correctly (**100% measured accuracy**); 100% precision among accepted matches; zero false matches; 165 exceptions including unconsumed bank credits; 10 non-captured payment attempts excluded. Processing time and throughput are measured on every run and vary by machine, so use the live batch report for the pitch rather than treating a previous runtime as a guarantee.

Metric definitions:

- **Match rate:** auto-matched captured payments / eligible captured payments.
- **Measured accuracy:** correct labels / all labelled cases.
- **Matched precision:** correct auto-matches / all labelled auto-matches.
- **False matches:** auto-matches whose expected label is an exception.
- **Throughput:** all source records processed / elapsed time.
- **Exceptions:** payment exceptions plus bank credits that remain without a unique settlement match.

For a live/imported batch without labels, accuracy and precision are returned as `null` and shown as “Not measurable”. In a mixed batch that contains imported or Razorpay records, FinPilot disables benchmark accuracy/precision altogether so external source rows cannot be misrepresented as a controlled benchmark.

## Run locally

Requirements: Python 3.11+ and Node.js 20+.

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp ../.env.example .env          # edit only when needed
uvicorn app.main:app --reload --port 8000
```

The backend creates its tables and seeds a 500-case synthetic benchmark on first startup when `DEMO_MODE=true`. When upgrading the earlier small synthetic seed, FinPilot refreshes only demo-sourced rows; imported and Razorpay-sourced records are preserved.

- Health: <http://localhost:8000/health>
- API docs: <http://localhost:8000/docs>

### 2. Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>.

The React app uses `http://localhost:8000` by default. Set `VITE_API_BASE_URL` for another API host.

### 3. Run tests

```bash
cd backend
PYTHONPATH=. pytest -q
```

### 4. Docker Compose

```bash
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8080>. Replace sample passwords/secrets before using a shared environment.

## Five-minute demo flow

1. Open **Reconciliation** and show the four independent data sources.
2. Run **Run batch close** against the 500-case synthetic benchmark.
3. Explain the match rate, labelled accuracy, matched precision, false matches and throughput.
4. Filter/show unresolved examples: amount mismatch, missing bank credit, duplicate payment reference and ambiguous UTR.
5. Click **Investigate** on an exception and show the evidence-based diagnosis/abstention.
6. Mark an exception reviewed; show the recorded review state.
7. Download the CSV close report.

Use the values generated by the current run in the pitch. Do not put illustrative figures in the presentation as if they were measured results.

## Import formats

All monetary fields use integer paise. ₹1,250.00 is `125000`.

- **Payments:** `payment_id, amount_paise, status`; optional `order_id, customer, currency, method, created_at`.
- **Orders:** `order_id, amount_paise`; optional `currency, created_at`. Template: `/api/reconciliation/templates/orders.csv`.
- **Settlements:** `settlement_id, payment_id, amount_paise`; optional `fee_paise, status, settled_at, utr`. Template: `/api/reconciliation/templates/settlements.csv`.
- **Bank statement credits:** `bank_transaction_id, amount_paise`; optional `utr, reference, description, transaction_date`. Template: `/api/reconciliation/templates/bank-statement.csv`.

Use the **Import source ledgers** panel on the Reconciliation page. Bank statement import expects credit rows; debit/expense ingestion is separate from settlement matching.

## Key API endpoints

| Area | Endpoint | Purpose |
|---|---|---|
| Reconciliation | `POST /api/reconciliation/run` | Run and persist a full batch |
| Reconciliation | `GET /api/reconciliation/batches/latest` | Latest batch and evidence |
| Reconciliation | `GET /api/reconciliation/batches/{id}/report.csv` | Export close report |
| Investigation | `POST /api/reconciliation/items/{payment_id}/investigate` | Explain an exception |
| Review | `POST /api/reconciliation/batches/{id}/items/{payment_id}/review` | Record human review |
| Payments import | `POST /api/imports/transactions.csv` | Import payment rows |
| Orders import | `POST /api/imports/orders.csv` | Import orders |
| Settlements import | `POST /api/imports/settlements.csv` | Import settlement report |
| Bank import | `POST /api/imports/bank-statement.csv` | Import bank credits |
| Razorpay | `POST /api/integrations/razorpay/sync` | Sync payment collection |
| Webhooks | `POST /api/webhooks/razorpay` | Verify and process supported webhooks |

## Razorpay Test Mode

1. Create Test Mode API credentials in the Razorpay dashboard.
2. Set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` in `backend/.env`.
3. Restart the backend and open **Integrations → Razorpay → Sync payments**.
4. Set `RAZORPAY_WEBHOOK_SECRET` to the secret configured on the webhook endpoint, then expose `/api/webhooks/razorpay` through a secure tunnel for testing.

This prototype syncs the available payment collection. Orders, settlements, refunds and bank statements can be imported through their CSV adapters; dedicated live Razorpay adapters for those sources are not yet implemented. Never use live keys for the hackathon demo. Keep secrets on the backend.

## Optional AI investigation

The local investigator works without an LLM key and returns deterministic evidence plus a recommended human-review step. To enable an OpenAI-compatible explanation provider:

```env
AI_API_KEY=your_provider_key
AI_BASE_URL=https://api.openai.com/v1
AI_MODEL=gpt-4o-mini
```

The model sees only bounded exception evidence. It may explain the evidence or abstain; it does not compute financial totals, decide matches, authorise refunds/transfers, or post journal entries.

## Security and prototype limitations

- This is a hackathon prototype, not a production accounting system.
- Authentication, production-grade tenant isolation, role-based access, encrypted integration-secret storage, and deployment hardening remain future work.
- Match decisions are deterministic and evidence-based. Amount/date fallback is restricted to unique exact-amount rows where neither side has a UTR.
- Benchmark accuracy/precision apply only to known synthetic labels. Never claim them for real merchant data without independently labelled ground truth.
- Cash-flow forecasting is a transparent 30-day net-movement baseline, not a bank-balance forecast; it excludes opening cash and unknown flows.
- Anomaly signals are not proof of fraud.
- Razorpay payment sync is implemented; full live order, refund, settlement and bank statement adapters are not yet implemented.
- FinPilot is read-only for money movement. It never initiates refunds, transfers or debits.
- Do not commit `.env`, API keys, webhook secrets or customer information.
