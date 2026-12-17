from datetime import datetime, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import Order, Payment, Settlement

engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base.metadata.create_all(bind=engine)


def override_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_db
client = TestClient(app)


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    now = datetime.now(timezone.utc)
    db.add(Order(id="ord_1", amount_paise=10000, created_at=now))
    db.add(Payment(id="pay_1", order_id="ord_1", customer="Test Buyer", amount_paise=10000, status="captured", method="upi", source="test", created_at=now))
    db.add(Settlement(id="set_1", payment_id="pay_1", amount_paise=9800, fee_paise=200, status="processed", settled_at=now))
    db.commit()
    db.close()


def test_health():
    assert client.get("/health").json()["status"] == "ok"


def test_reconciliation_matches_after_recorded_fee():
    payload = client.get("/api/reconciliation/results").json()
    assert payload["count"] == 1
    assert payload["items"][0]["status"] == "matched"


def test_dashboard_uses_captured_payment_values():
    payload = client.get("/api/dashboard/summary").json()
    assert payload["captured_revenue"] == 100.0
    assert payload["captured_count"] == 1


def test_copilot_returns_evidence_based_response():
    payload = client.post("/api/ai/chat", json={"message": "Summarize my revenue"}).json()
    assert "₹100.00" in payload["answer"]
    assert payload["mode"] == "evidence-based local copilot"


def test_amount_mismatch_is_flagged():
    db = TestingSession()
    now = datetime.now(timezone.utc)
    db.add(Order(id="ord_bad", amount_paise=20000, created_at=now))
    db.add(Payment(id="pay_bad", order_id="ord_bad", customer="Mismatch Buyer", amount_paise=18000, status="captured", method="card", source="test", created_at=now))
    db.commit()
    db.close()
    payload = client.get("/api/reconciliation/results").json()
    item = next(row for row in payload["items"] if row["payment_id"] == "pay_bad")
    assert item["status"] == "amount_mismatch"
    assert item["difference"] == 20.0


def test_webhook_signature_and_idempotency(monkeypatch):
    import hashlib
    import hmac
    import json
    from app.config import settings

    monkeypatch.setattr(settings, "razorpay_webhook_secret", "webhook-test-secret")
    raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_hook_1", "amount": 12500, "status": "captured", "created_at": 1797071400}}}}).encode()
    signature = hmac.new(b"webhook-test-secret", raw, hashlib.sha256).hexdigest()
    headers = {"X-Razorpay-Signature": signature, "X-Razorpay-Event-Id": "evt_test_001", "Content-Type": "application/json"}
    first = client.post("/api/webhooks/razorpay", content=raw, headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == "accepted"
    second = client.post("/api/webhooks/razorpay", content=raw, headers=headers)
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate_ignored"


def test_invalid_webhook_signature_is_rejected(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "razorpay_webhook_secret", "webhook-test-secret")
    response = client.post("/api/webhooks/razorpay", content=b'{"event":"payment.captured"}', headers={"X-Razorpay-Signature": "invalid"})
    assert response.status_code == 400


def test_anomaly_flags_shared_order_reference():
    db = TestingSession()
    now = datetime.now(timezone.utc)
    db.add(Payment(id="pay_2", order_id="ord_1", customer="Second payment", amount_paise=10000, status="captured", method="upi", source="test", created_at=now))
    db.commit()
    db.close()
    payload = client.get("/api/anomalies").json()
    assert any(item["payment_id"] in {"pay_1", "pay_2"} and item["risk_level"] == "critical" for item in payload["items"])


def test_500_record_benchmark_reports_measured_metrics():
    from app.models import BankTransaction, BenchmarkTruth, ReconciliationBatch, ReconciliationItem, ReconciliationReview, Refund, Expense
    from app.seed import seed_demo
    from app.reconciliation import run_reconciliation_batch

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    seeded = seed_demo(db, reset=True)
    assert seeded["payments"] == 500
    assert db.query(BenchmarkTruth).count() == 500
    assert db.query(BankTransaction).count() >= 450

    result = run_reconciliation_batch(db)
    batch = result["batch"]
    assert batch["evaluation_mode"] == "ground_truth_benchmark"
    assert batch["eligible_records"] == 490
    assert batch["matched_count"] == 390
    assert batch["measured_accuracy_pct"] == 100.0
    assert batch["matched_precision_pct"] == 100.0
    assert batch["false_matches"] == 0
    assert batch["records_processed"] >= 1800
    assert batch["processing_ms"] > 0
    assert any(item["status"] == "ambiguous_bank_match" for item in result["items"])
    assert any(item["status"] == "bank_credit_missing" for item in result["items"])
    db.close()


def test_unlabelled_batch_does_not_claim_accuracy():
    from app.models import BankTransaction, ReconciliationBatch, ReconciliationItem, ReconciliationReview, BenchmarkTruth, Refund, Expense
    from app.reconciliation import run_reconciliation_batch

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    result = run_reconciliation_batch(db)
    batch = result["batch"]
    assert batch["evaluation_mode"] == "unlabelled_live_data"
    assert batch["ground_truth_count"] == 0
    assert batch["measured_accuracy_pct"] is None
    assert batch["matched_precision_pct"] is None
    db.close()


def test_batch_review_is_audited():
    from app.seed import seed_demo
    from app.models import ReconciliationReview, ReconciliationBatch, ReconciliationItem, BenchmarkTruth, BankTransaction, Refund, Expense

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    seed_demo(db, reset=True)
    db.close()
    response = client.post("/api/reconciliation/run")
    assert response.status_code == 200
    batch_id = response.json()["batch"]["id"]
    review = client.post(
        f"/api/reconciliation/batches/{batch_id}/items/pay_bench_0390/review",
        json={"decision": "confirmed_exception", "note": "Checked source records."},
    )
    assert review.status_code == 200
    latest = client.get("/api/reconciliation/batches/latest").json()
    item = next(x for x in latest["items"] if x["payment_id"] == "pay_bench_0390")
    assert item["review_status"] == "confirmed_exception"
    assert item["review_note"] == "Checked source records."
    assert len(item["review_history"]) == 1


def test_bank_statement_csv_import_can_complete_three_way_close():
    csv_text = (
        "bank_transaction_id,amount_paise,reference,description,transaction_date\n"
        "bank_test_1,9800,set_1,RAZORPAY SETTLEMENT,2026-12-17T10:00:00+00:00\n"
    )
    response = client.post(
        "/api/imports/bank-statement.csv",
        files={"file": ("bank.csv", csv_text, "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["imported_or_updated"] == 1
    batch = client.post("/api/reconciliation/run").json()
    item = next(row for row in batch["items"] if row["payment_id"] == "pay_1")
    assert item["status"] == "matched"
    assert item["match_method"] == "unique_amount_date"


def test_demo_reset_preserves_imported_payment_records():
    from app.models import Payment
    db = TestingSession()
    db.add(Payment(id="pay_external_keep", order_id=None, customer="Imported", amount_paise=10000, status="captured", method="upi", source="imported"))
    db.commit()
    db.close()
    response = client.post("/api/demo/reset")
    assert response.status_code == 200
    db = TestingSession()
    assert db.get(Payment, "pay_external_keep") is not None
    assert db.query(Payment).filter(Payment.source == "demo").count() == 500
    db.close()


def test_investigation_returns_evidence_and_safe_recommendation():
    from app.models import ReconciliationReview, ReconciliationBatch, ReconciliationItem, BenchmarkTruth, BankTransaction, Refund, Expense
    from app.seed import seed_demo

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    seed_demo(db, reset=True)
    db.close()
    client.post("/api/reconciliation/run")
    response = client.post("/api/reconciliation/items/pay_bench_0390/investigate")
    assert response.status_code == 200
    data = response.json()
    assert data["payment_id"] == "pay_bench_0390"
    assert data["decision"] == "human_review_required"
    assert data["evidence"]["recorded_order_amount_inr"] is not None
    assert "human reviewer" in data["recommended_next_step"]


def test_settlement_with_utr_does_not_match_bank_credit_without_utr_by_amount_only():
    from app.models import BankTransaction, ReconciliationBatch, ReconciliationItem, ReconciliationReview, BenchmarkTruth, Refund, Expense
    from app.seed import seed_demo

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    now = datetime.now(timezone.utc)
    db.add(Order(id="ord_utr", amount_paise=10000, created_at=now))
    db.add(Payment(id="pay_utr", order_id="ord_utr", customer="UTR Buyer", amount_paise=10000, status="captured", method="upi", source="test", created_at=now))
    db.add(Settlement(id="set_utr", payment_id="pay_utr", amount_paise=9800, fee_paise=200, utr="UTR-EXPECTED", status="processed", settled_at=now))
    db.add(BankTransaction(id="bank_without_utr", amount_paise=9800, utr=None, reference="unrelated", description="Amount-only lookalike", transaction_date=now, source="imported"))
    db.commit()
    db.close()
    result = client.post("/api/reconciliation/run")
    assert result.status_code == 200
    item = next(row for row in result.json()["items"] if row["payment_id"] == "pay_utr")
    assert item["status"] == "bank_credit_missing"


def test_mixed_source_batch_does_not_claim_benchmark_accuracy():
    from app.models import BankTransaction, ReconciliationBatch, ReconciliationItem, ReconciliationReview, BenchmarkTruth, Refund, Expense
    from app.seed import seed_demo

    db = TestingSession()
    for table in (ReconciliationReview, ReconciliationItem, ReconciliationBatch, BenchmarkTruth, BankTransaction, Refund, Settlement, Payment, Order, Expense):
        db.query(table).delete(synchronize_session=False)
    db.commit()
    seed_demo(db, reset=True)
    now = datetime.now(timezone.utc)
    db.add(BankTransaction(id="bank_imported_extra", amount_paise=12345, utr=None, reference="external", description="Imported bank record", transaction_date=now, source="imported"))
    db.commit()
    db.close()
    result = client.post("/api/reconciliation/run")
    assert result.status_code == 200
    batch = result.json()["batch"]
    assert batch["dataset_source"] == "mixed"
    assert batch["evaluation_mode"] == "unlabelled_mixed_data"
    assert batch["ground_truth_count"] == 0
    assert batch["measured_accuracy_pct"] is None
    assert batch["matched_precision_pct"] is None
