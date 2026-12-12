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
