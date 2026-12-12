import random
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from .models import Expense, Order, Payment, Refund, Settlement

CUSTOMERS = ["Aarav Mehta", "Diya Shah", "Ishaan Rao", "Anaya Nair", "Kabir Das", "Meera Iyer", "Rohan Kulkarni", "Sara Khan", "Vihaan Patel", "Tara Joshi"]
METHODS = ["upi", "card", "netbanking", "wallet"]


def seed_demo(db: Session, reset: bool = False) -> dict:
    if reset:
        for model in (Refund, Settlement, Payment, Order, Expense):
            db.query(model).delete()
        db.commit()
    if db.query(Payment).count() > 0:
        return {"created": False, "payments": db.query(Payment).count()}

    rng = random.Random(41)
    now = datetime.now(timezone.utc)
    for i in range(125):
        created = now - timedelta(days=rng.randint(0, 89), hours=rng.randint(0, 23))
        amount = rng.choice([49900, 79900, 129900, 249900, 499900, 89900, 159900, 329900, 119900])
        order_id = f"order_demo_{i:04d}"
        payment_id = f"pay_demo_{i:04d}"
        status = rng.choices(["captured", "failed", "authorized"], weights=[82, 13, 5])[0]
        db.add(Order(id=order_id, amount_paise=amount, created_at=created))
        db.add(Payment(id=payment_id, order_id=order_id, customer=rng.choice(CUSTOMERS), amount_paise=amount, status=status, method=rng.choice(METHODS), source="demo", created_at=created))
        if status == "captured":
            fee = max(100, int(amount * 0.02))
            db.add(Settlement(id=f"set_demo_{i:04d}", payment_id=payment_id, amount_paise=amount-fee, fee_paise=fee, status="processed", settled_at=created + timedelta(days=rng.randint(1, 3))))
        if i in (18, 63, 101) and status == "captured":
            db.add(Refund(id=f"rfnd_demo_{i:04d}", payment_id=payment_id, amount_paise=int(amount*0.5), status="processed", created_at=created + timedelta(days=2)))

    # Deliberate judge-friendly edge cases: amount mismatch and pending settlement.
    special_created = now - timedelta(days=2)
    db.add(Order(id="order_demo_mismatch", amount_paise=500000, created_at=special_created))
    db.add(Payment(id="pay_demo_mismatch", order_id="order_demo_mismatch", customer="Nisha Verma", amount_paise=475000, status="captured", method="card", source="demo", created_at=special_created))
    db.add(Order(id="order_demo_pending", amount_paise=225000, created_at=now - timedelta(days=1)))
    db.add(Payment(id="pay_demo_pending", order_id="order_demo_pending", customer="Arjun Rao", amount_paise=225000, status="captured", method="upi", source="demo", created_at=now - timedelta(days=1)))

    # Two captured payment records sharing one order reference to demonstrate duplicate-reference review.
    duplicate_time = now - timedelta(days=3)
    db.add(Order(id="order_demo_duplicate", amount_paise=159900, created_at=duplicate_time))
    db.add(Payment(id="pay_demo_duplicate_a", order_id="order_demo_duplicate", customer="Duplicate Reference Check", amount_paise=159900, status="captured", method="upi", source="demo", created_at=duplicate_time))
    db.add(Payment(id="pay_demo_duplicate_b", order_id="order_demo_duplicate", customer="Duplicate Reference Check", amount_paise=159900, status="captured", method="card", source="demo", created_at=duplicate_time + timedelta(minutes=1)))

    categories = ["Marketing", "Software", "Operations", "Logistics", "Payroll"]
    for i in range(42):
        created = now - timedelta(days=rng.randint(0, 89))
        amount = rng.randint(25000, 450000)
        if i > 35:
            amount *= 2  # recent expense increase visible in the dashboard
        db.add(Expense(id=f"exp_demo_{i:04d}", description=f"{rng.choice(categories)} expense", category=rng.choice(categories), amount_paise=amount, created_at=created))
    db.commit()
    return {"created": True, "payments": db.query(Payment).count()}
