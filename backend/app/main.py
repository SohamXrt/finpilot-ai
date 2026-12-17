import csv
import hashlib
import hmac
import io
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, engine, get_db, ensure_compat_schema
from .finance import build_insights, cashflow_forecast, dashboard_summary, detect_anomalies, reconciliation_results, rupees
from .models import (BankTransaction, BenchmarkTruth, Expense, Order, Payment, Refund, ReconciliationBatch, ReconciliationItem, ReconciliationReview, Settlement, WebhookEvent)
from .seed import seed_demo
from .reconciliation import batch_csv, batch_items, batch_to_dict, run_reconciliation_batch

@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_compat_schema()
    if settings.demo_mode:
        from .database import SessionLocal
        db = SessionLocal()
        try:
            seed_demo(db)
            if db.query(Payment).count() and not db.query(ReconciliationBatch).count():
                run_reconciliation_batch(db, persist=True)
        finally:
            db.close()
    yield


app = FastAPI(title="FinPilot AI API", version="0.1.0", description="Evidence-based financial intelligence for small businesses.", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


def money_payload(p: Payment) -> dict:
    return {"id": p.id, "order_id": p.order_id, "customer": p.customer, "amount": rupees(p.amount_paise), "amount_paise": p.amount_paise, "currency": p.currency, "status": p.status, "method": p.method, "source": p.source, "created_at": p.created_at.isoformat()}


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "finpilot-ai-api", "version": "0.1.0"}


@app.get("/api/dashboard/summary")
def get_dashboard_summary(db: Session = Depends(get_db)) -> dict:
    return dashboard_summary(db)


@app.get("/api/dashboard/analytics")
def get_analytics(db: Session = Depends(get_db)) -> dict:
    payments = db.query(Payment).all()
    grouped: dict[str, dict[str, int]] = {}
    for p in payments:
        month = p.created_at.strftime("%b %Y")
        grouped.setdefault(month, {"captured": 0, "failed": 0, "authorized": 0})
        grouped[month][p.status if p.status in grouped[month] else "authorized"] += p.amount_paise if p.status == "captured" else 0
    revenue = [{"period": k, "revenue": rupees(v["captured"])} for k, v in sorted(grouped.items(), key=lambda kv: datetime.strptime(kv[0], "%b %Y"))]
    status_counts = {"captured": 0, "failed": 0, "authorized": 0}
    for p in payments:
        status_counts[p.status if p.status in status_counts else "authorized"] += 1
    return {"revenue_by_month": revenue, "payment_status": [{"status": k, "count": v} for k, v in status_counts.items()], "cashflow": cashflow_forecast(db, 30)["forecast"][:14]}


@app.get("/api/transactions")
def list_transactions(status: str | None = None, search: str | None = None, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)) -> dict:
    query = db.query(Payment)
    if status:
        query = query.filter(Payment.status == status)
    if search:
        term = f"%{search.strip()}%"
        query = query.filter((Payment.id.ilike(term)) | (Payment.customer.ilike(term)) | (Payment.order_id.ilike(term)))
    rows = query.order_by(Payment.created_at.desc()).limit(limit).all()
    return {"items": [money_payload(p) for p in rows], "count": len(rows)}


@app.get("/api/reconciliation/results")
def get_reconciliation(db: Session = Depends(get_db)) -> dict:
    results = reconciliation_results(db)
    return {"items": results, "count": len(results), "matched": sum(1 for x in results if x["status"] == "matched"), "needs_review": sum(1 for x in results if x["status"] not in ("matched", "not_captured"))}


@app.post("/api/reconciliation/run")
def run_reconciliation(db: Session = Depends(get_db)) -> dict:
    """Run a complete multi-source batch and persist its evidence and metrics."""
    result = run_reconciliation_batch(db, persist=True)
    return {"status": "completed", **result}


@app.get("/api/reconciliation/batches/latest")
def get_latest_reconciliation_batch(db: Session = Depends(get_db)) -> dict:
    batch = db.query(ReconciliationBatch).order_by(ReconciliationBatch.created_at.desc()).first()
    if not batch:
        return {"batch": None, "items": []}
    return {"batch": batch_to_dict(batch), "items": batch_items(db, batch.id)}


@app.get("/api/reconciliation/batches/{batch_id}")
def get_reconciliation_batch(batch_id: str, db: Session = Depends(get_db)) -> dict:
    batch = db.get(ReconciliationBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Reconciliation batch not found.")
    return {"batch": batch_to_dict(batch), "items": batch_items(db, batch.id)}


@app.get("/api/reconciliation/batches/{batch_id}/report.csv")
def download_reconciliation_batch(batch_id: str, db: Session = Depends(get_db)) -> StreamingResponse:
    batch = db.get(ReconciliationBatch, batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="Reconciliation batch not found.")
    content = batch_csv(batch, batch_items(db, batch.id))
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=finpilot-close-{batch_id[:8]}.csv"})


@app.post("/api/reconciliation/batches/{batch_id}/items/{payment_id}/review")
def review_reconciliation_item(batch_id: str, payment_id: str, payload: dict[str, Any], db: Session = Depends(get_db)) -> dict:
    decision = str(payload.get("decision", "")).strip()
    note = str(payload.get("note", "")).strip()
    if decision not in {"confirmed_exception", "approved_match"}:
        raise HTTPException(status_code=422, detail="Decision must be confirmed_exception or approved_match.")
    item = db.query(ReconciliationItem).filter(
        ReconciliationItem.batch_id == batch_id,
        ReconciliationItem.payment_id == payment_id,
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Payment item not found in this batch.")
    if decision == "approved_match" and item.status != "matched":
        raise HTTPException(status_code=409, detail="An exception cannot be approved as a match. Investigate or confirm the exception instead.")
    if decision == "confirmed_exception" and item.status == "matched":
        raise HTTPException(status_code=409, detail="This item is already matched by the deterministic rules. Use approved_match to acknowledge it.")
    item.review_status = decision
    item.review_note = note[:1000] or None
    item.reviewed_at = datetime.now(timezone.utc)
    db.add(ReconciliationReview(batch_id=batch_id, payment_id=payment_id, decision=decision, note=note[:1000] or None))
    db.commit()
    return {"status": "review_saved", "payment_id": payment_id, "decision": decision, "reviewed_at": item.reviewed_at.isoformat()}


@app.post("/api/reconciliation/items/{payment_id}/investigate")
async def investigate_reconciliation_item(payment_id: str, db: Session = Depends(get_db)) -> dict:
    payment = db.get(Payment, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found.")
    latest = db.query(ReconciliationBatch).order_by(ReconciliationBatch.created_at.desc()).first()
    item = None
    if latest:
        item = db.query(ReconciliationItem).filter(ReconciliationItem.batch_id == latest.id, ReconciliationItem.payment_id == payment_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Run a reconciliation batch before investigating this payment.")
    evidence = json.loads(item.evidence_json or "{}")
    investigation = {
        "payment_id": payment.id,
        "status": item.status,
        "finding": item.explanation,
        "evidence": {
            "payment_amount_inr": rupees(payment.amount_paise),
            "order_id": payment.order_id,
            "recorded_order_amount_inr": evidence.get("order_amount"),
            "settlement_amount_inr": evidence.get("settlement_amount"),
            "bank_amount_inr": evidence.get("bank_amount"),
            "bank_transaction_id": item.bank_transaction_id,
            "match_method": item.match_method,
            "confidence": item.confidence,
        },
        "recommended_next_step": "Review the source records and supporting bank reference. Do not post an adjustment until a human reviewer verifies the discrepancy.",
        "mode": "evidence-based local investigation",
        "decision": "human_review_required" if item.status != "matched" else "matched_by_deterministic_rules",
    }
    if settings.ai_api_key and item.status != "matched":
        try:
            prompt = (
                "You are FinPilot's finance exception investigator. Use only the supplied evidence. "
                "Do not invent missing transaction data, do arithmetic, assert fraud, or recommend moving money. "
                "Explain the likely category, what evidence exists, what is missing, and one safe human-review step. "
                "If evidence is insufficient, explicitly abstain.\n\n" + json.dumps(investigation["evidence"], default=str)
            )
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post(
                    f"{settings.ai_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.ai_api_key}"},
                    json={"model": settings.ai_model, "temperature": 0.1, "messages": [
                        {"role": "system", "content": "You are a cautious finance operations investigator. Never fabricate evidence or authorize financial actions."},
                        {"role": "user", "content": prompt},
                    ]},
                )
                response.raise_for_status()
                investigation["ai_explanation"] = response.json()["choices"][0]["message"]["content"]
                investigation["mode"] = f"LLM-assisted investigation ({settings.ai_model})"
        except Exception:
            investigation["mode"] = "evidence-based local investigation (AI provider unavailable; fallback used)"
    return investigation


@app.get("/api/cashflow/forecast")
def get_cashflow(days: int = Query(30, ge=7, le=90), db: Session = Depends(get_db)) -> dict:
    return cashflow_forecast(db, days)


@app.get("/api/anomalies")
def get_anomalies(db: Session = Depends(get_db)) -> dict:
    items = detect_anomalies(db)
    return {"items": items, "count": len(items)}


@app.get("/api/insights")
def get_insights(db: Session = Depends(get_db)) -> dict:
    return {"items": build_insights(db)}


def local_copilot_answer(question: str, db: Session) -> dict:
    summary = dashboard_summary(db)
    forecast = cashflow_forecast(db, 30)
    recon = reconciliation_results(db)
    anomalies = detect_anomalies(db)
    q = question.lower()
    references: list[str] = []
    if any(word in q for word in ["unreconcil", "mismatch", "discrepanc", "settlement"]):
        pending = [r for r in recon if r["status"] not in ("matched", "not_captured")]
        references = [r["payment_id"] for r in pending[:5]]
        answer = f"I found {len(pending)} captured payment record(s) that need review. The recorded difference/pending amount is ₹{sum(r['difference'] for r in pending):,.2f}. The main statuses are: " + ", ".join(sorted({r['status'] for r in pending})) + ". Open the Reconciliation Centre to inspect each payment, linked order and settlement evidence."
    elif any(word in q for word in ["forecast", "cash flow", "cashflow", "shortage"]):
        answer = f"Based on the last 30 days of recorded settlements minus recorded expenses, the estimated net movement over the next 30 days is ₹{forecast['projected_net_movement']:,.2f}. Average daily net movement is ₹{forecast['average_daily_net_movement']:,.2f}. This is not a bank-balance prediction because the opening cash balance and unrecorded cash flows are not available."
    elif any(word in q for word in ["fraud", "suspicious", "anomal", "risk"]):
        references = [a["payment_id"] for a in anomalies[:5]]
        answer = f"The configured anomaly rules currently flag {len(anomalies)} item(s). These are investigation signals, not proof of fraud. Review the risk level, transaction value and reason on the Risk Monitor page before taking action."
    elif any(word in q for word in ["refund", "return"]):
        answer = f"Processed refunds total ₹{summary['refund_total']:,.2f} in the current dataset. This figure includes records with a processed refund status only."
    elif any(word in q for word in ["revenue", "sales", "payment", "summary", "financial", "business"]):
        answer = f"Here is the current financial snapshot: captured payment value ₹{summary['captured_revenue']:,.2f} across {summary['captured_count']} captured payments; processed refunds ₹{summary['refund_total']:,.2f}; recorded net settlements ₹{summary['net_settlements']:,.2f}; payment failure rate {summary['failure_rate']}%. There are {summary['unreconciled_count']} non-matched reconciliation records."
    else:
        answer = f"I can help inspect revenue, refunds, reconciliation, cash-flow estimates and transaction anomalies. Current captured payment value is ₹{summary['captured_revenue']:,.2f}, with {summary['unreconciled_count']} reconciliation item(s) needing review. Try asking: 'Why are some payments unreconciled?' or 'Forecast net cash movement for 30 days.'"
    return {"answer": answer, "references": references, "mode": "evidence-based local copilot", "data_source": summary["data_source"]}


@app.post("/api/ai/chat")
async def ai_chat(payload: dict[str, Any], db: Session = Depends(get_db)) -> dict:
    question = str(payload.get("message", "")).strip()
    if not question:
        raise HTTPException(status_code=422, detail="Message is required.")
    if len(question) > 1500:
        raise HTTPException(status_code=422, detail="Message must be 1,500 characters or fewer.")
    evidence = local_copilot_answer(question, db)
    if settings.ai_api_key:
        try:
            context = json.dumps({"summary": dashboard_summary(db), "cashflow": cashflow_forecast(db, 30), "reconciliation": reconciliation_results(db)[:30], "anomalies": detect_anomalies(db)[:20]}, default=str)
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post(f"{settings.ai_base_url.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {settings.ai_api_key}"}, json={"model": settings.ai_model, "temperature": 0.2, "messages": [{"role": "system", "content": "You are FinPilot AI, a careful financial analyst. Use only the supplied evidence. Do not invent figures. Explicitly state uncertainty and that estimates are not bank balances. Never claim anomaly equals fraud. Return a concise answer with recommended next steps."}, {"role": "user", "content": f"Question: {question}\nFinancial evidence: {context}"}]})
                response.raise_for_status()
                answer = response.json()["choices"][0]["message"]["content"]
                return {**evidence, "answer": answer, "mode": f"LLM-assisted ({settings.ai_model})"}
        except Exception:
            # Keep the verified deterministic fallback available if the provider is unavailable.
            evidence["mode"] = "evidence-based local copilot (AI provider unavailable; fallback used)"
    return evidence


@app.get("/api/reports/summary.csv")
def download_summary_csv(db: Session = Depends(get_db)) -> StreamingResponse:
    summary = dashboard_summary(db)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Metric", "Value", "Unit"])
    for key, value in summary.items():
        writer.writerow([key, value, "INR" if isinstance(value, (int, float)) and key not in ("captured_count", "failed_count", "failure_rate", "unreconciled_count") else ""])
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=finpilot-financial-summary.csv"})


@app.post("/api/demo/reset")
def reset_demo(db: Session = Depends(get_db)) -> dict:
    result = seed_demo(db, reset=True)
    batch = run_reconciliation_batch(db, persist=True) if db.query(Payment).count() else None
    return {"message": "Synthetic demo records reset successfully. Imported and Razorpay-sourced records were preserved.", **result, "latest_batch": batch["batch"] if batch else None}


@app.get("/api/integrations/razorpay/status")
def razorpay_status() -> dict:
    configured = bool(settings.razorpay_key_id and settings.razorpay_key_secret)
    return {"configured": configured, "mode": "test" if (settings.razorpay_key_id or "").startswith("rzp_test_") else ("live" if configured else "not connected"), "capabilities": ["payments sync", "webhook verification", "CSV import"], "note": "Settlement and bank statement records may require separate account access or CSV import."}


@app.post("/api/integrations/razorpay/sync")
async def sync_razorpay(db: Session = Depends(get_db)) -> dict:
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        raise HTTPException(status_code=400, detail="Configure RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in backend/.env first.")
    imported = 0
    updated = 0
    skip = 0
    async with httpx.AsyncClient(auth=(settings.razorpay_key_id, settings.razorpay_key_secret), timeout=25) as client:
        for page in range(5):
            response = await client.get("https://api.razorpay.com/v1/payments", params={"count": 100, "skip": page * 100})
            if response.status_code == 429:
                await __import__("asyncio").sleep(1.5 * (page + 1))
                response = await client.get("https://api.razorpay.com/v1/payments", params={"count": 100, "skip": page * 100})
            if response.status_code in (401, 403):
                raise HTTPException(status_code=502, detail="Razorpay rejected the credentials or permissions. Verify the API keys and account access.")
            if response.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"Razorpay API returned HTTP {response.status_code}.")
            items = response.json().get("items", [])
            if not items:
                break
            for item in items:
                payment_id = item.get("id")
                if not payment_id or not isinstance(item.get("amount"), int):
                    skip += 1
                    continue
                created_at = datetime.fromtimestamp(item.get("created_at", int(time.time())), tz=timezone.utc)
                payment = db.get(Payment, payment_id)
                values = {"order_id": item.get("order_id"), "customer": str(item.get("email") or item.get("contact") or "Razorpay customer"), "amount_paise": item["amount"], "currency": item.get("currency", "INR"), "status": item.get("status", "unknown"), "method": item.get("method", "unknown"), "source": "razorpay", "created_at": created_at}
                if payment:
                    for key, value in values.items():
                        setattr(payment, key, value)
                    updated += 1
                else:
                    db.add(Payment(id=payment_id, **values))
                    imported += 1
            db.commit()
            if len(items) < 100:
                break
    return {"status": "completed", "imported": imported, "updated": updated, "skipped": skip, "note": "Payment records synced. Reconciliation requires matching local/imported order, refund and settlement records."}


@app.post("/api/imports/transactions.csv")
async def import_transactions_csv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a CSV file.")
    content = (await file.read()).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(content))
    required = {"payment_id", "amount_paise", "status"}
    if not required.issubset(set(reader.fieldnames or [])):
        raise HTTPException(status_code=400, detail="CSV must include payment_id, amount_paise and status columns.")
    imported = 0
    for row in reader:
        try:
            payment_id = row["payment_id"].strip()
            amount = int(row["amount_paise"])
            if not payment_id or amount < 0:
                continue
            payment = db.get(Payment, payment_id)
            values = {"order_id": row.get("order_id") or None, "customer": row.get("customer") or "Imported customer", "amount_paise": amount, "currency": row.get("currency") or "INR", "status": row["status"].strip().lower(), "method": row.get("method") or "unknown", "source": "imported", "created_at": datetime.fromisoformat(row["created_at"]) if row.get("created_at") else datetime.now(timezone.utc)}
            if payment:
                for key, value in values.items():
                    setattr(payment, key, value)
            else:
                db.add(Payment(id=payment_id, **values))
            imported += 1
        except (ValueError, TypeError):
            continue
    db.commit()
    return {"imported_or_updated": imported}


async def _csv_rows(file: UploadFile, required: set[str]) -> list[dict[str, str]]:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Upload a CSV file.")
    raw = await file.read()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="CSV files must be 10 MB or smaller.")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must use UTF-8 encoding.") from exc
    reader = csv.DictReader(io.StringIO(content))
    if not required.issubset(set(reader.fieldnames or [])):
        raise HTTPException(status_code=400, detail=f"CSV must include: {', '.join(sorted(required))}.")
    return list(reader)


def _parse_csv_date(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


@app.post("/api/imports/orders.csv")
async def import_orders_csv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict:
    rows = await _csv_rows(file, {"order_id", "amount_paise"})
    changed = 0
    for row in rows:
        try:
            order_id = row["order_id"].strip()
            amount = int(row["amount_paise"])
            if not order_id or amount < 0:
                continue
            order = db.get(Order, order_id)
            values = {"amount_paise": amount, "currency": row.get("currency") or "INR", "source": "imported", "created_at": _parse_csv_date(row.get("created_at"))}
            if order:
                for key, value in values.items():
                    setattr(order, key, value)
            else:
                db.add(Order(id=order_id, **values))
            changed += 1
        except (ValueError, TypeError):
            continue
    db.commit()
    return {"imported_or_updated": changed, "source": "imported"}


@app.post("/api/imports/settlements.csv")
async def import_settlements_csv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict:
    rows = await _csv_rows(file, {"settlement_id", "payment_id", "amount_paise"})
    changed = 0
    for row in rows:
        try:
            settlement_id = row["settlement_id"].strip()
            payment_id = row["payment_id"].strip()
            amount = int(row["amount_paise"])
            fee = int(row.get("fee_paise") or 0)
            if not settlement_id or not payment_id or amount < 0 or fee < 0:
                continue
            settlement = db.query(Settlement).filter(Settlement.payment_id == payment_id).first()
            values = {"id": settlement_id, "amount_paise": amount, "fee_paise": fee, "status": (row.get("status") or "processed").strip().lower(), "settled_at": _parse_csv_date(row.get("settled_at")) if row.get("settled_at") else None, "utr": row.get("utr") or None, "source": "imported"}
            if settlement:
                for key, value in values.items():
                    setattr(settlement, key, value)
            else:
                db.add(Settlement(payment_id=payment_id, **values))
            changed += 1
        except (ValueError, TypeError):
            continue
    db.commit()
    return {"imported_or_updated": changed, "source": "imported"}


@app.post("/api/imports/bank-statement.csv")
async def import_bank_statement_csv(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict:
    rows = await _csv_rows(file, {"bank_transaction_id", "amount_paise"})
    changed = 0
    for row in rows:
        try:
            bank_id = row["bank_transaction_id"].strip()
            amount = int(row["amount_paise"])
            # Only bank credits are reconciliation candidates in this MVP.
            if not bank_id or amount < 0:
                continue
            bank_row = db.get(BankTransaction, bank_id)
            values = {"amount_paise": amount, "currency": row.get("currency") or "INR", "utr": row.get("utr") or None, "reference": row.get("reference") or None, "description": row.get("description") or "Imported bank statement credit", "transaction_date": _parse_csv_date(row.get("transaction_date")), "source": "imported"}
            if bank_row:
                for key, value in values.items():
                    setattr(bank_row, key, value)
            else:
                db.add(BankTransaction(id=bank_id, **values))
            changed += 1
        except (ValueError, TypeError):
            continue
    db.commit()
    return {"imported_or_updated": changed, "source": "imported", "note": "Import credit rows. Debits/expenses are not considered bank settlement matches."}


@app.get("/api/reconciliation/templates/orders.csv")
def orders_csv_template() -> StreamingResponse:
    content = "order_id,amount_paise,currency,created_at\norder_001,125000,INR,2026-12-01T10:00:00+00:00\n"
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=finpilot-orders-template.csv"})


@app.get("/api/reconciliation/templates/settlements.csv")
def settlements_csv_template() -> StreamingResponse:
    content = "settlement_id,payment_id,amount_paise,fee_paise,status,settled_at,utr\nset_001,pay_001,122500,2500,processed,2026-12-02T10:00:00+00:00,UTR001\n"
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=finpilot-settlements-template.csv"})


@app.get("/api/reconciliation/templates/bank-statement.csv")
def bank_csv_template() -> StreamingResponse:
    content = "bank_transaction_id,amount_paise,utr,reference,description,transaction_date\nbank_001,122500,UTR001,set_001,RAZORPAY SETTLEMENT,2026-12-02T10:00:00+00:00\n"
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=finpilot-bank-statement-template.csv"})


@app.post("/api/webhooks/razorpay")
async def razorpay_webhook(request: Request, x_razorpay_signature: str | None = Header(default=None), x_razorpay_event_id: str | None = Header(default=None), db: Session = Depends(get_db)) -> dict:
    if not settings.razorpay_webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured.")
    raw_body = await request.body()
    if not x_razorpay_signature:
        raise HTTPException(status_code=400, detail="Missing X-Razorpay-Signature header.")
    expected = hmac.new(settings.razorpay_webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, x_razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.") from exc
    event_id = x_razorpay_event_id or hashlib.sha256(raw_body).hexdigest()
    if db.query(WebhookEvent).filter(WebhookEvent.event_id == event_id).first():
        return {"status": "duplicate_ignored"}
    event_type = str(payload.get("event", "unknown"))
    db.add(WebhookEvent(event_id=event_id, event_type=event_type, payload=raw_body.decode("utf-8"), processed=False))
    entity = (payload.get("payload", {}).get("payment", {}) or {}).get("entity", {})
    if entity.get("id"):
        payment = db.get(Payment, entity["id"])
        if payment:
            payment.status = entity.get("status", payment.status)
        elif isinstance(entity.get("amount"), int):
            created_at = datetime.fromtimestamp(entity.get("created_at", int(time.time())), tz=timezone.utc)
            db.add(Payment(id=entity["id"], order_id=entity.get("order_id"), customer=str(entity.get("email") or entity.get("contact") or "Webhook customer"), amount_paise=entity["amount"], currency=entity.get("currency", "INR"), status=entity.get("status", "unknown"), method=entity.get("method", "unknown"), source="razorpay", created_at=created_at))
    event = db.query(WebhookEvent).filter(WebhookEvent.event_id == event_id).first()
    if event:
        event.processed = True
    db.commit()
    return {"status": "accepted", "event": event_type}


@app.get("/api/transactions/template.csv")
def transaction_csv_template() -> StreamingResponse:
    content = "payment_id,order_id,customer,amount_paise,currency,status,method,created_at\nexample_pay_001,example_order_001,Example Customer,125000,INR,captured,upi,2026-12-01T10:30:00+00:00\n"
    return StreamingResponse(iter([content]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=finpilot-transactions-template.csv"})
