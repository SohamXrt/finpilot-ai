import random
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from .models import (
    BankTransaction, BenchmarkTruth, Expense, Order, Payment, Refund,
    ReconciliationBatch, ReconciliationItem, ReconciliationReview, Settlement,
)

CUSTOMERS = [
    "Aarav Mehta", "Diya Shah", "Ishaan Rao", "Anaya Nair", "Kabir Das",
    "Meera Iyer", "Rohan Kulkarni", "Sara Khan", "Vihaan Patel", "Tara Joshi",
]
METHODS = ["upi", "card", "netbanking", "wallet"]
BENCHMARK_PAYMENT_COUNT = 500


def _clear_demo_tables(db: Session) -> None:
    """Remove only synthetic rows; imported and gateway records are preserved."""
    demo_payment_ids = [row[0] for row in db.query(Payment.id).filter(Payment.source == "demo").all()]
    demo_order_ids = [row[0] for row in db.query(Payment.order_id).filter(Payment.source == "demo", Payment.order_id.is_not(None)).distinct().all()]
    demo_batch_ids = [row[0] for row in db.query(ReconciliationBatch.id).filter(ReconciliationBatch.dataset_source == "demo").all()]

    if demo_batch_ids:
        db.query(ReconciliationReview).filter(ReconciliationReview.batch_id.in_(demo_batch_ids)).delete(synchronize_session=False)
        db.query(ReconciliationItem).filter(ReconciliationItem.batch_id.in_(demo_batch_ids)).delete(synchronize_session=False)
        db.query(ReconciliationBatch).filter(ReconciliationBatch.id.in_(demo_batch_ids)).delete(synchronize_session=False)
    if demo_payment_ids:
        db.query(BenchmarkTruth).filter(BenchmarkTruth.payment_id.in_(demo_payment_ids)).delete(synchronize_session=False)
        db.query(Refund).filter(Refund.payment_id.in_(demo_payment_ids)).delete(synchronize_session=False)
        db.query(Settlement).filter(Settlement.payment_id.in_(demo_payment_ids)).delete(synchronize_session=False)
        db.query(Payment).filter(Payment.id.in_(demo_payment_ids)).delete(synchronize_session=False)
    db.query(BankTransaction).filter(BankTransaction.source == "demo").delete(synchronize_session=False)
    db.query(Expense).filter(Expense.source == "demo").delete(synchronize_session=False)

    if demo_order_ids:
        still_used = {row[0] for row in db.query(Payment.order_id).filter(Payment.order_id.in_(demo_order_ids)).all()}
        removable = [order_id for order_id in demo_order_ids if order_id not in still_used]
        if removable:
            db.query(Order).filter(Order.id.in_(removable)).delete(synchronize_session=False)
    db.commit()


def seed_demo(db: Session, reset: bool = False) -> dict:
    """Create a deterministic 500-payment reconciliation benchmark.

    Ground-truth labels are stored separately from operational records and are
    consulted only by the evaluation code after the matcher has made a decision.
    """
    existing = db.query(Payment).count()
    if reset:
        _clear_demo_tables(db)
        existing = 0
    elif existing:
        demo_count = db.query(Payment).filter(Payment.source == "demo").count()
        if existing == demo_count and demo_count < BENCHMARK_PAYMENT_COUNT:
            # Upgrade the earlier smaller synthetic dataset automatically.
            _clear_demo_tables(db)
            existing = 0
        else:
            return {
                "created": False,
                "payments": existing,
                "benchmark_size": BENCHMARK_PAYMENT_COUNT,
            }

    rng = random.Random(41)
    now = datetime.now(timezone.utc)
    scenario_counts = {
        "matched": 390,
        "payment_order_amount_mismatch": 20,
        "missing_order": 15,
        "settlement_pending": 15,
        "bank_credit_missing": 15,
        "bank_amount_mismatch": 15,
        "ambiguous_bank_match": 10,
        "duplicate_payment_reference": 10,
        "not_captured": 10,
    }
    scenario_for_index: list[str] = []
    for scenario, count in scenario_counts.items():
        scenario_for_index.extend([scenario] * count)
    assert len(scenario_for_index) == BENCHMARK_PAYMENT_COUNT

    duplicate_order_ids = [f"order_bench_duplicate_{i:02d}" for i in range(5)]
    categories = ["Marketing", "Software", "Operations", "Logistics", "Payroll"]

    for i, scenario in enumerate(scenario_for_index):
        created = now - timedelta(days=rng.randint(0, 89), hours=rng.randint(0, 23))
        amount = rng.choice([49900, 79900, 89900, 119900, 129900, 159900, 249900, 329900, 499900])
        payment_id = f"pay_bench_{i:04d}"
        order_id: str | None = f"order_bench_{i:04d}"
        status = "captured"

        if scenario == "not_captured":
            status = "failed" if i % 2 == 0 else "authorized"
        if scenario == "missing_order":
            order_id = None
        if scenario == "duplicate_payment_reference":
            # Ten payment rows intentionally share five order references.
            pair = (i - 480) // 2
            order_id = duplicate_order_ids[pair]
            amount = 159900

        order_amount = amount + 2500 if scenario == "payment_order_amount_mismatch" else amount
        if order_id:
            # Insert each shared duplicate order only once.
            if scenario != "duplicate_payment_reference" or (i - 480) % 2 == 0:
                db.add(Order(id=order_id, amount_paise=order_amount, created_at=created))

        db.add(Payment(
            id=payment_id,
            order_id=order_id,
            customer=rng.choice(CUSTOMERS),
            amount_paise=amount,
            status=status,
            method=rng.choice(METHODS),
            source="demo",
            created_at=created,
        ))
        db.add(BenchmarkTruth(
            payment_id=payment_id,
            expected_status=("not_captured" if status != "captured" else {
                "payment_order_amount_mismatch": "payment_order_amount_mismatch",
                "missing_order": "missing_order",
                "settlement_pending": "settlement_pending",
                "bank_credit_missing": "bank_credit_missing",
                "bank_amount_mismatch": "bank_amount_mismatch",
                "ambiguous_bank_match": "ambiguous_bank_match",
                "duplicate_payment_reference": "duplicate_payment_reference",
            }.get(scenario, "matched")),
            scenario=scenario,
        ))

        if status != "captured" or scenario == "settlement_pending":
            continue

        fee = max(100, int(amount * 0.02))
        refund_amount = 0
        if scenario == "matched" and i % 47 == 0:
            refund_amount = int(amount * 0.10)
            db.add(Refund(
                id=f"rfnd_bench_{i:04d}", payment_id=payment_id,
                amount_paise=refund_amount, status="processed",
                created_at=created + timedelta(days=1),
            ))
        settlement_amount = amount - fee - refund_amount
        utr = f"UTRFP{i:07d}"
        settled_at = created + timedelta(days=rng.randint(1, 3))
        settlement_id = f"set_bench_{i:04d}"
        db.add(Settlement(
            id=settlement_id,
            payment_id=payment_id,
            amount_paise=settlement_amount,
            fee_paise=fee,
            status="processed",
            settled_at=settled_at,
            utr=utr,
        ))

        if scenario == "bank_credit_missing":
            continue

        bank_amount = settlement_amount + 2500 if scenario == "bank_amount_mismatch" else settlement_amount
        bank_id = f"bank_bench_{i:04d}"
        db.add(BankTransaction(
            id=bank_id,
            amount_paise=bank_amount,
            utr=utr,
            reference=settlement_id,
            description=f"RAZORPAY SETTLEMENT {utr}",
            transaction_date=settled_at,
            source="demo",
        ))
        if scenario == "ambiguous_bank_match":
            # Duplicate reference makes the bank-side evidence ambiguous.
            db.add(BankTransaction(
                id=f"bank_bench_duplicate_{i:04d}",
                amount_paise=bank_amount,
                utr=utr,
                reference=f"duplicate-{settlement_id}",
                description=f"DUPLICATE BANK CREDIT {utr}",
                transaction_date=settled_at,
                source="demo",
            ))

    for i in range(90):
        created = now - timedelta(days=rng.randint(0, 89))
        amount = rng.randint(25000, 450000)
        if i >= 78:
            amount *= 2  # visible late-period expense increase for demo discussion
        category = rng.choice(categories)
        db.add(Expense(
            id=f"exp_bench_{i:04d}", description=f"{category} expense",
            category=category, amount_paise=amount, created_at=created,
        ))

    db.commit()
    return {
        "created": True,
        "payments": db.query(Payment).count(),
        "orders": db.query(Order).count(),
        "settlements": db.query(Settlement).count(),
        "bank_transactions": db.query(BankTransaction).count(),
        "benchmark_size": BENCHMARK_PAYMENT_COUNT,
        "scenarios": scenario_counts,
    }
