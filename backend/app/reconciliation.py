"""Evidence-first reconciliation and benchmark evaluation.

The matcher is deterministic. Ground-truth labels are read only after each
operational decision, and only for explicitly seeded benchmark records.
"""
from __future__ import annotations

import csv
import io
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from .models import (
    BankTransaction, BenchmarkTruth, Expense, Order, Payment, Refund,
    ReconciliationBatch, ReconciliationItem, ReconciliationReview, Settlement,
)
from .finance import rupees


def _normalise_dt(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _candidate_bank_rows(settlement: Settlement, bank_rows: list[BankTransaction], used_ids: set[str]) -> tuple[list[BankTransaction], str]:
    available = [row for row in bank_rows if row.id not in used_ids]
    if settlement.utr:
        exact = [row for row in available if row.utr and row.utr.strip().casefold() == settlement.utr.strip().casefold()]
        # Once a settlement provides a UTR, a missing/different bank UTR is
        # not sufficient evidence. Do not fall back to an amount/date look-alike.
        return (exact, "exact_utr") if exact else ([], "none")
    # Amount/date fallback is only allowed when neither source supplies a UTR.
    available = [row for row in available if not row.utr]
    settled_at = _normalise_dt(settlement.settled_at)
    if settled_at:
        candidates = []
        for row in available:
            row_date = _normalise_dt(row.transaction_date)
            if row.amount_paise == settlement.amount_paise and row_date and abs((row_date.date() - settled_at.date()).days) <= 3:
                candidates.append(row)
        if candidates:
            return candidates, "unique_amount_date"
    return [], "none"


def _as_item(payment: Payment, status: str, explanation: str, method: str = "none", confidence: float = 0.0,
             order: Order | None = None, settlement: Settlement | None = None,
             bank: BankTransaction | None = None, refund_paise: int = 0) -> dict:
    return {
        "payment_id": payment.id,
        "order_id": payment.order_id,
        "customer": payment.customer,
        "amount": rupees(payment.amount_paise),
        "order_amount": rupees(order.amount_paise) if order else None,
        "settlement_amount": rupees(settlement.amount_paise) if settlement else None,
        "bank_amount": rupees(bank.amount_paise) if bank else None,
        "refund_amount": rupees(refund_paise),
        "difference": rupees(abs((settlement.amount_paise if settlement else payment.amount_paise) - (bank.amount_paise if bank else 0))) if status == "bank_amount_mismatch" else rupees(abs((order.amount_paise - payment.amount_paise))) if status == "payment_order_amount_mismatch" and order else 0,
        "status": status,
        "match_method": method,
        "confidence": confidence,
        "explanation": explanation,
        "bank_transaction_id": bank.id if bank else None,
        "created_at": payment.created_at.isoformat(),
        "ground_truth_available": False,
        "is_correct": None,
        "review_status": "pending",
        "review_note": None,
    }


def run_reconciliation_batch(db: Session, persist: bool = True) -> dict:
    started = time.perf_counter()
    payments = db.query(Payment).order_by(Payment.created_at.asc()).all()
    orders = {row.id: row for row in db.query(Order).all()}
    settlements = {row.payment_id: row for row in db.query(Settlement).all()}
    bank_rows = db.query(BankTransaction).order_by(BankTransaction.transaction_date.asc()).all()
    refunds_by_payment: dict[str, int] = defaultdict(int)
    for refund in db.query(Refund).filter(Refund.status == "processed").all():
        refunds_by_payment[refund.payment_id] += refund.amount_paise
    captured_per_order = Counter(p.order_id for p in payments if p.status == "captured" and p.order_id)
    used_bank_ids: set[str] = set()
    items: list[dict] = []
    eligible = 0

    for payment in payments:
        if payment.status != "captured":
            items.append(_as_item(payment, "not_captured", f"Payment status is {payment.status}; it is excluded from captured-payment reconciliation."))
            continue

        eligible += 1
        order = orders.get(payment.order_id) if payment.order_id else None
        settlement = settlements.get(payment.id)
        refund_paise = refunds_by_payment.get(payment.id, 0)

        if not order:
            item = _as_item(payment, "missing_order", "No order record links to this captured payment. The record is held for review.")
        elif captured_per_order[payment.order_id] > 1:
            item = _as_item(payment, "duplicate_payment_reference", "Multiple captured payments reference the same order. FinPilot will not choose one automatically.", order=order)
        elif order.amount_paise != payment.amount_paise:
            item = _as_item(payment, "payment_order_amount_mismatch", "The captured payment amount differs from the linked order amount.", order=order)
        elif not settlement or settlement.status != "processed":
            item = _as_item(payment, "settlement_pending", "The payment and order agree, but no processed settlement record is available.", order=order)
        else:
            expected_net = payment.amount_paise - settlement.fee_paise - refund_paise
            if expected_net != settlement.amount_paise:
                item = _as_item(payment, "settlement_amount_mismatch", "Recorded settlement does not equal payment less the recorded fee and processed refunds.", order=order, settlement=settlement, refund_paise=refund_paise)
            else:
                candidates, method = _candidate_bank_rows(settlement, bank_rows, used_bank_ids)
                if len(candidates) > 1:
                    item = _as_item(payment, "ambiguous_bank_match", f"{len(candidates)} bank rows match the settlement evidence. No bank row was selected automatically.", method=method, confidence=0.0, order=order, settlement=settlement, refund_paise=refund_paise)
                elif not candidates:
                    item = _as_item(payment, "bank_credit_missing", "No bank-statement credit could be tied to this processed settlement using the available UTR or unique amount/date evidence.", order=order, settlement=settlement, refund_paise=refund_paise)
                else:
                    bank = candidates[0]
                    used_bank_ids.add(bank.id)
                    if bank.amount_paise != settlement.amount_paise:
                        item = _as_item(payment, "bank_amount_mismatch", "A bank row references the settlement, but its amount differs from the recorded settlement amount.", method=method, confidence=1.0 if method == "exact_utr" else 0.93, order=order, settlement=settlement, bank=bank, refund_paise=refund_paise)
                    else:
                        item = _as_item(payment, "matched", "Payment, order, processed settlement, recorded fees/refunds and bank credit agree.", method=method, confidence=1.0 if method == "exact_utr" else 0.93, order=order, settlement=settlement, bank=bank, refund_paise=refund_paise)
        items.append(item)

    # Bank credits with no settlement evidence are surfaced as independent exceptions.
    for bank in bank_rows:
        if bank.id not in used_bank_ids:
            items.append({
                "payment_id": None,
                "order_id": None,
                "customer": "Bank statement",
                "amount": rupees(bank.amount_paise),
                "order_amount": None,
                "settlement_amount": None,
                "bank_amount": rupees(bank.amount_paise),
                "refund_amount": 0.0,
                "difference": rupees(bank.amount_paise),
                "status": "unmatched_bank_credit",
                "match_method": "none",
                "confidence": 0.0,
                "explanation": "This bank-statement credit was not consumed by a unique settlement match. Review its source and reference.",
                "bank_transaction_id": bank.id,
                "created_at": bank.transaction_date.isoformat(),
                "ground_truth_available": False,
                "is_correct": None,
                "review_status": "pending",
                "review_note": None,
            })

    # Evaluation is deliberately a second phase: the matcher above has already
    # completed every operational decision without reading benchmark labels.
    # Labels are valid only for the isolated synthetic benchmark, never for a
    # batch that contains any imported or gateway source records.
    source_values = set()
    for model in (Payment, Order, Settlement, BankTransaction, Refund):
        source_values.update(value for (value,) in db.query(model.source).distinct().all() if value)
    dataset_source = "demo" if source_values == {"demo"} else ("mixed" if source_values else "imported_or_live")
    truths = {row.payment_id: row.expected_status for row in db.query(BenchmarkTruth).all()} if dataset_source == "demo" else {}
    for item in items:
        payment_id = item.get("payment_id")
        if payment_id and payment_id in truths:
            item["ground_truth_available"] = True
            item["is_correct"] = item["status"] == truths[payment_id]

    captured_items = [item for item in items if item["payment_id"] and item["status"] != "not_captured"]
    matched = [item for item in captured_items if item["status"] == "matched"]
    exceptions = [item for item in captured_items if item["status"] != "matched"]
    truth_items = [item for item in items if item["payment_id"] and item["ground_truth_available"]]
    correct_labels = sum(1 for item in truth_items if item["is_correct"] is True)
    truth_matches = [item for item in truth_items if item["status"] == "matched"]
    false_matches = sum(1 for item in truth_matches if item["is_correct"] is False)
    accuracy = round(correct_labels / len(truth_items) * 100, 2) if truth_items else None
    precision = round((len(truth_matches) - false_matches) / len(truth_matches) * 100, 2) if truth_matches and truth_items else None

    records_processed = len(payments) + len(orders) + len(settlements) + len(bank_rows)
    processing_ms = max((time.perf_counter() - started) * 1000, 0.001)
    throughput = round(records_processed / (processing_ms / 1000), 2)
    match_rate = round(len(matched) / eligible * 100, 2) if eligible else 0.0
    evaluation_mode = "ground_truth_benchmark" if truth_items and dataset_source == "demo" else ("unlabelled_mixed_data" if dataset_source == "mixed" else "unlabelled_live_data")

    summary = {
        "id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset_source": dataset_source,
        "evaluation_mode": evaluation_mode,
        "records_processed": records_processed,
        "eligible_records": eligible,
        "matched_count": len(matched),
        "exception_count": len(exceptions) + sum(1 for item in items if item["status"] == "unmatched_bank_credit"),
        "excluded_count": len(payments) - eligible,
        "match_rate_pct": match_rate,
        "measured_accuracy_pct": accuracy,
        "matched_precision_pct": precision,
        "false_matches": false_matches,
        "ground_truth_count": len(truth_items),
        "processing_ms": round(processing_ms, 3),
        "throughput_records_per_sec": throughput,
    }

    if persist:
        batch_values = {key: value for key, value in summary.items() if key != "created_at"}
        batch_values["created_at"] = datetime.now(timezone.utc)
        batch = ReconciliationBatch(**batch_values)
        db.add(batch)
        db.flush()
        for item in items:
            db.add(ReconciliationItem(
                batch_id=batch.id,
                payment_id=item["payment_id"],
                bank_transaction_id=item["bank_transaction_id"],
                status=item["status"],
                match_method=item["match_method"],
                confidence=item["confidence"],
                explanation=item["explanation"],
                evidence_json=json.dumps(item, default=str),
                is_correct=item["is_correct"],
            ))
        db.commit()

    return {"batch": summary, "items": items}


def batch_to_dict(batch: ReconciliationBatch) -> dict:
    return {
        key: getattr(batch, key) for key in (
            "id", "created_at", "dataset_source", "evaluation_mode", "records_processed",
            "eligible_records", "matched_count", "exception_count", "excluded_count",
            "match_rate_pct", "measured_accuracy_pct", "matched_precision_pct",
            "false_matches", "ground_truth_count", "processing_ms", "throughput_records_per_sec",
        )
    } | {"created_at": batch.created_at.isoformat()}


def batch_items(db: Session, batch_id: str) -> list[dict]:
    rows = db.query(ReconciliationItem).filter(ReconciliationItem.batch_id == batch_id).order_by(ReconciliationItem.id.asc()).all()
    review_rows = db.query(ReconciliationReview).filter(ReconciliationReview.batch_id == batch_id).order_by(ReconciliationReview.created_at.asc()).all()
    history_by_payment: dict[str, list[dict]] = defaultdict(list)
    for review in review_rows:
        history_by_payment[review.payment_id].append({
            "decision": review.decision,
            "note": review.note,
            "reviewer": review.reviewer,
            "created_at": review.created_at.isoformat(),
        })
    items = []
    for row in rows:
        try:
            item = json.loads(row.evidence_json or "{}")
        except json.JSONDecodeError:
            item = {}
        item.update({
            "review_status": row.review_status,
            "review_note": row.review_note,
            "review_history": history_by_payment.get(row.payment_id or "", []),
        })
        items.append(item)
    return items


def batch_csv(batch: ReconciliationBatch, items: list[dict]) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["FinPilot AI Reconciliation Close Report"])
    for key, value in batch_to_dict(batch).items():
        writer.writerow([key, value])
    writer.writerow([])
    writer.writerow(["payment_id", "bank_transaction_id", "status", "match_method", "confidence", "amount_inr", "difference_inr", "explanation", "review_status", "review_note", "review_history_json"])
    for item in items:
        writer.writerow([item.get("payment_id"), item.get("bank_transaction_id"), item.get("status"), item.get("match_method"), item.get("confidence"), item.get("amount"), item.get("difference"), item.get("explanation"), item.get("review_status"), item.get("review_note"), json.dumps(item.get("review_history", []), ensure_ascii=False)])
    return output.getvalue()
