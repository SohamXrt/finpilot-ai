# FinPilot AI — Reconciliation Architecture

## Product loop

FinPilot closes one finance-operations loop: ingest independent finance ledgers, reconcile only when the evidence is sufficient, route unresolved records to a human, and produce a measurable close report.

```text
Payments ledger ─┐
Orders ledger ────┼──> Normalise source records
Settlements ─────┤          |
Bank credits ────┘          v
                    Deterministic matcher
                    - exact UTR
                    - payment/order IDs
                    - amount and fee arithmetic
                    - processed refunds
                    - unique amount/date fallback
                    - duplicate/ambiguous detection
                              |
                 ┌────────────┴─────────────┐
                 v                          v
          Verified matches            Exception queue
                 |                          |
                 |                  Evidence-based investigator
                 |                  (LLM optional; abstains on gaps)
                 |                          |
                 └────────────┬─────────────┘
                              v
                     Human review & audit
                              |
                              v
                   Reconciliation close report
```

## Matching policy

1. A payment must be captured to enter payment reconciliation. Failed and authorised attempts are counted as excluded, not as matches.
2. The payment must resolve to one order, and the payment amount must equal the order amount.
3. One captured payment per order is required. Shared order references are flagged rather than guessed.
4. A processed settlement must exist. Its net amount must equal payment amount less recorded fees and processed refunds.
5. A bank credit is matched by exact UTR. If neither side has a UTR, FinPilot may use a unique exact-amount candidate within a three-day date window. A different or missing UTR is not replaced by a look-alike amount.
6. Multiple candidates, missing sources, and amount differences remain exceptions. The matcher never posts a journal entry or moves money.

## Benchmark design

The deterministic generator creates 500 payment cases over a 90-day period, with independent order, settlement and bank-credit rows. The generator also creates expenses for the separate cash-flow screen.

| Expected payment outcome | Cases |
|---|---:|
| Matched across all sources | 390 |
| Payment/order amount mismatch | 20 |
| Missing order | 15 |
| Settlement pending | 15 |
| Bank credit missing | 15 |
| Bank amount mismatch | 15 |
| Ambiguous bank reference | 10 |
| Duplicate payment reference | 10 |
| Failed/authorised (excluded) | 10 |
| **Total** | **500** |

Ground-truth labels live in a separate `benchmark_truth` table. The matching algorithm does not read those labels when making a decision; the evaluation stage compares its output with the labels afterwards. Each payment, order, settlement, refund and bank row carries source provenance. If any source row is imported or Razorpay-connected, the batch is marked mixed and benchmark accuracy/precision are withheld altogether; the application never treats external records as labelled benchmark observations.

## Metric definitions

- **Match rate:** auto-matched captured payments / eligible captured payments.
- **Measured accuracy:** correctly classified labelled payment cases / all labelled payment cases.
- **Matched precision:** correctly auto-matched labelled payments / all auto-matched labelled payments.
- **False matches:** auto-matched labelled cases whose expected outcome was an exception.
- **Throughput:** source records processed (payments + orders + settlements + bank rows) / elapsed matching time.
- **Exception count:** payment-level exceptions plus independent bank credits left without a unique settlement match.

When a batch has no ground-truth labels, measured accuracy and matched precision are `null`/“Not measurable”. For a mixed import and benchmark dataset, those metrics describe only the labelled benchmark subset, not the live/imported records.

## Evidence and human review

Every batch is persisted in `reconciliation_batches`; each decision and its evidence snapshot is stored in `reconciliation_items`. A human review is written to `reconciliation_reviews` as an append-only event while the item also keeps its latest review state. The CSV close report includes batch metrics and all match/exception rows.

The optional LLM investigator receives a bounded evidence object for a specific exception. It is instructed to abstain when evidence is insufficient, not to perform arithmetic, not to assert fraud, and not to authorise any financial action. Deterministic rules remain authoritative for matching.

## API additions

- `POST /api/reconciliation/run` — run and persist a batch.
- `GET /api/reconciliation/batches/latest` — latest batch summary and item evidence.
- `GET /api/reconciliation/batches/{batch_id}` — retrieve a batch.
- `GET /api/reconciliation/batches/{batch_id}/report.csv` — export close report.
- `POST /api/reconciliation/items/{payment_id}/investigate` — explain one exception using bounded evidence.
- `POST /api/reconciliation/batches/{batch_id}/items/{payment_id}/review` — record human review.
- `POST /api/imports/orders.csv` — import orders ledger.
- `POST /api/imports/settlements.csv` — import settlement report.
- `POST /api/imports/bank-statement.csv` — import bank credit rows.

Existing payment CSV import remains available at `POST /api/imports/transactions.csv`.
