from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    source: Mapped[str] = mapped_column(String(24), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    customer: Mapped[str] = mapped_column(String(160), default="Unknown customer")
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(24), index=True)
    method: Mapped[str] = mapped_column(String(32), default="upi")
    source: Mapped[str] = mapped_column(String(24), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Refund(Base):
    __tablename__ = "refunds"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), index=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="processed")
    source: Mapped[str] = mapped_column(String(24), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Settlement(Base):
    __tablename__ = "settlements"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id"), unique=True, index=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_paise: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="processed")
    source: Mapped[str] = mapped_column(String(24), default="demo")
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    utr: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(180))
    category: Mapped[str] = mapped_column(String(60), index=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(24), default="demo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)


Index("ix_payments_created_status", Payment.created_at, Payment.status)


class BankTransaction(Base):
    """A bank-statement credit/debit imported for reconciliation."""
    __tablename__ = "bank_transactions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    utr: Mapped[str | None] = mapped_column(String(96), nullable=True, index=True)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    description: Mapped[str] = mapped_column(String(240), default="")
    transaction_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    source: Mapped[str] = mapped_column(String(24), default="import")


class BenchmarkTruth(Base):
    """Hidden evaluation labels for synthetic benchmark data only."""
    __tablename__ = "benchmark_truth"
    payment_id: Mapped[str] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"), primary_key=True)
    expected_status: Mapped[str] = mapped_column(String(48), nullable=False)
    scenario: Mapped[str] = mapped_column(String(100), nullable=False)


class ReconciliationBatch(Base):
    __tablename__ = "reconciliation_batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    dataset_source: Mapped[str] = mapped_column(String(32), default="unknown")
    evaluation_mode: Mapped[str] = mapped_column(String(40), default="unlabelled_live_data")
    records_processed: Mapped[int] = mapped_column(Integer, default=0)
    eligible_records: Mapped[int] = mapped_column(Integer, default=0)
    matched_count: Mapped[int] = mapped_column(Integer, default=0)
    exception_count: Mapped[int] = mapped_column(Integer, default=0)
    excluded_count: Mapped[int] = mapped_column(Integer, default=0)
    match_rate_pct: Mapped[float] = mapped_column(Float, default=0.0)
    measured_accuracy_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    matched_precision_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    false_matches: Mapped[int] = mapped_column(Integer, default=0)
    ground_truth_count: Mapped[int] = mapped_column(Integer, default=0)
    processing_ms: Mapped[float] = mapped_column(Float, default=0.0)
    throughput_records_per_sec: Mapped[float] = mapped_column(Float, default=0.0)


class ReconciliationItem(Base):
    __tablename__ = "reconciliation_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("reconciliation_batches.id", ondelete="CASCADE"), index=True)
    payment_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    bank_transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    match_method: Mapped[str] = mapped_column(String(48), default="none")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    is_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    review_status: Mapped[str] = mapped_column(String(32), default="pending")
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


Index("ix_bank_transactions_date_amount", BankTransaction.transaction_date, BankTransaction.amount_paise)
Index("ix_reconciliation_items_batch_payment", ReconciliationItem.batch_id, ReconciliationItem.payment_id)


class ReconciliationReview(Base):
    __tablename__ = "reconciliation_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("reconciliation_batches.id", ondelete="CASCADE"), index=True)
    payment_id: Mapped[str] = mapped_column(String(64), index=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer: Mapped[str] = mapped_column(String(100), default="local_owner")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
