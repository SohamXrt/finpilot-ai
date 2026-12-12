from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import median
from sqlalchemy.orm import Session
from .models import Expense, Order, Payment, Refund, Settlement


def rupees(paise: int | None) -> float:
    return round((paise or 0) / 100, 2)


def dashboard_summary(db: Session) -> dict:
    payments = db.query(Payment).all()
    refunds = db.query(Refund).filter(Refund.status == "processed").all()
    settlements = db.query(Settlement).filter(Settlement.status == "processed").all()
    expenses = db.query(Expense).all()
    captured = [p for p in payments if p.status == "captured"]
    failed = [p for p in payments if p.status == "failed"]
    captured_total = sum(p.amount_paise for p in captured)
    refund_total = sum(r.amount_paise for r in refunds)
    settled_total = sum(s.amount_paise for s in settlements)
    expense_total = sum(e.amount_paise for e in expenses)
    unmatched = reconciliation_results(db)
    unreconciled = [r for r in unmatched if r["status"] != "matched"]
    return {
        "payment_volume": rupees(sum(p.amount_paise for p in payments)),
        "captured_revenue": rupees(captured_total),
        "captured_count": len(captured),
        "failed_count": len(failed),
        "failure_rate": round(len(failed) / max(len(payments), 1) * 100, 1),
        "refund_total": rupees(refund_total),
        "net_settlements": rupees(settled_total),
        "unreconciled_count": len(unreconciled),
        "unreconciled_amount": rupees(sum(r["difference_paise"] for r in unreconciled)),
        "expense_total": rupees(expense_total),
        "estimated_net_movement": rupees(settled_total - expense_total),
        "data_source": "demo" if all(p.source == "demo" for p in payments) else "mixed",
        "data_note": "Demo figures are synthetic and are not live bank balances." if payments and all(p.source == "demo" for p in payments) else "Settlement totals are payment-gateway records, not a verified bank balance.",
    }


def reconciliation_results(db: Session) -> list[dict]:
    payments = db.query(Payment).order_by(Payment.created_at.desc()).all()
    settlements = {s.payment_id: s for s in db.query(Settlement).all()}
    results = []
    for payment in payments:
        order = db.get(Order, payment.order_id) if payment.order_id else None
        settlement = settlements.get(payment.id)
        refunds = db.query(Refund).filter(Refund.payment_id == payment.id).all()
        refund_total = sum(r.amount_paise for r in refunds if r.status == "processed")
        expected_after_refunds = (order.amount_paise - refund_total) if order else None
        if payment.status != "captured":
            status = "not_captured"
            diff = 0
            explanation = f"Payment status is {payment.status}; it is excluded from captured-payment settlement matching."
        elif not order:
            status = "unmatched"
            diff = payment.amount_paise
            explanation = "No linked order was found for this payment."
        elif payment.amount_paise != order.amount_paise:
            status = "amount_mismatch"
            diff = abs(order.amount_paise - payment.amount_paise)
            explanation = "The captured payment amount differs from the linked order amount."
        elif not settlement:
            status = "settlement_pending"
            diff = payment.amount_paise - refund_total
            explanation = "The payment and order match, but no settlement record is available yet."
        else:
            expected = payment.amount_paise - settlement.fee_paise - refund_total
            diff = abs(expected - settlement.amount_paise)
            status = "matched" if diff == 0 else "settlement_difference"
            explanation = "Payment, order, recorded fees, refunds and settlement match." if diff == 0 else "The settlement amount differs from the recorded payment less fees and refunds."
        results.append({"payment_id": payment.id, "order_id": payment.order_id, "customer": payment.customer, "amount": rupees(payment.amount_paise), "order_amount": rupees(order.amount_paise) if order else None, "settlement_amount": rupees(settlement.amount_paise) if settlement else None, "refund_amount": rupees(refund_total), "status": status, "difference_paise": diff, "difference": rupees(diff), "explanation": explanation, "created_at": payment.created_at.isoformat()})
    return results


def cashflow_forecast(db: Session, days: int = 30) -> dict:
    days = max(7, min(days, 90))
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=30)
    settlements = db.query(Settlement).filter(Settlement.status == "processed", Settlement.settled_at >= start).all()
    expenses = db.query(Expense).filter(Expense.created_at >= start).all()
    net_30 = sum(s.amount_paise for s in settlements) - sum(e.amount_paise for e in expenses)
    daily_net = net_30 / 30
    recent_daily = defaultdict(int)
    for s in settlements:
        if s.settled_at:
            recent_daily[s.settled_at.date().isoformat()] += s.amount_paise
    for e in expenses:
        recent_daily[e.created_at.date().isoformat()] -= e.amount_paise
    daily_values = list(recent_daily.values())
    variability = (max(daily_values) - min(daily_values)) / 100 if len(daily_values) > 1 else 0
    forecast = []
    cumulative = 0
    for i in range(1, days + 1):
        amount = int(daily_net)
        cumulative += amount
        forecast.append({"day": (now + timedelta(days=i)).date().isoformat(), "predicted_net_movement": rupees(amount), "cumulative_predicted_movement": rupees(cumulative)})
    return {"days": days, "historical_30d_net_movement": rupees(net_30), "average_daily_net_movement": rupees(int(daily_net)), "projected_net_movement": rupees(int(daily_net * days)), "daily_variability_indicator": round(variability, 2), "method": "30-day historical average of recorded settlements minus recorded expenses", "confidence": "limited" if len(daily_values) < 14 else "moderate", "warning": "This is a net-movement estimate, not a bank-balance forecast. It excludes opening cash, unrecorded expenses and uncertain future receipts.", "forecast": forecast}


def detect_anomalies(db: Session) -> list[dict]:
    payments = db.query(Payment).filter(Payment.status == "captured").all()
    if not payments:
        return []
    amounts = [p.amount_paise for p in payments]
    typical = median(amounts)
    order_counts = defaultdict(list)
    for p in payments:
        order_counts[p.order_id].append(p)
    results = []
    for p in payments:
        reasons = []
        level = "medium"
        if typical and p.amount_paise >= typical * 3:
            reasons.append("Transaction value is at least 3× the median captured payment.")
            level = "high"
        if p.order_id and len(order_counts[p.order_id]) > 1:
            reasons.append("Multiple captured payment records reference the same order.")
            level = "critical"
        if reasons:
            results.append({"id": p.id, "payment_id": p.id, "customer": p.customer, "amount": rupees(p.amount_paise), "risk_level": level, "reason": " ".join(reasons), "detection_method": "rules", "created_at": p.created_at.isoformat(), "recommendation": "Review the order, payment timeline and customer history before taking action."})
    # Repeated failures by the same customer in a short window.
    failed = db.query(Payment).filter(Payment.status == "failed").all()
    failed_by_customer = defaultdict(list)
    for p in failed:
        failed_by_customer[p.customer].append(p)
    for customer, rows in failed_by_customer.items():
        if len(rows) >= 3:
            p = sorted(rows, key=lambda x: x.created_at, reverse=True)[0]
            results.append({"id": f"failure-pattern-{customer}", "payment_id": p.id, "customer": customer, "amount": rupees(sum(x.amount_paise for x in rows)), "risk_level": "medium", "reason": f"{len(rows)} failed payment attempts are associated with this customer in the demo dataset.", "detection_method": "rules", "created_at": p.created_at.isoformat(), "recommendation": "Check the failure reasons and contact the customer through your normal support process."})

    # Use an unsupervised model only when there is enough transaction history to establish a baseline.
    if len(payments) >= 30:
        try:
            import math
            import numpy as np
            from sklearn.ensemble import IsolationForest
            features = np.array([[math.log1p(p.amount_paise), p.created_at.hour, p.created_at.weekday()] for p in payments], dtype=float)
            model = IsolationForest(n_estimators=120, contamination=min(0.08, max(0.03, 3 / len(payments))), random_state=42)
            predictions = model.fit_predict(features)
            existing_ids = {item["payment_id"] for item in results}
            for payment, prediction in zip(payments, predictions):
                if prediction == -1 and payment.id not in existing_ids:
                    results.append({"id": f"ml-{payment.id}", "payment_id": payment.id, "customer": payment.customer, "amount": rupees(payment.amount_paise), "risk_level": "medium", "reason": "Isolation Forest marked this payment as unusual relative to the current transaction amount and timing patterns.", "detection_method": "isolation_forest", "created_at": payment.created_at.isoformat(), "recommendation": "Review the transaction context and compare it with similar customer activity; this statistical signal is not proof of fraud."})
        except (ImportError, ValueError):
            # Rule-based monitoring remains available if the optional ML runtime is unavailable.
            pass
    order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    return sorted(results, key=lambda x: order.get(x["risk_level"], 0), reverse=True)


def build_insights(db: Session) -> list[dict]:
    summary = dashboard_summary(db)
    insights = []
    if summary["unreconciled_count"]:
        insights.append({"severity": "high", "title": f"{summary['unreconciled_count']} records need reconciliation", "description": f"The current dataset contains ₹{summary['unreconciled_amount']:,.2f} in recorded discrepancies or pending settlement amounts. Review the reconciliation queue.", "evidence": f"{summary['unreconciled_count']} non-matched payment records"})
    if summary["failure_rate"] >= 10:
        insights.append({"severity": "medium", "title": "Payment failure rate needs attention", "description": f"{summary['failure_rate']}% of recorded payment attempts are marked failed. Review failure reasons and checkout reliability.", "evidence": f"{summary['failed_count']} failed payments"})
    forecast = cashflow_forecast(db, 30)
    if forecast["projected_net_movement"] < 0:
        insights.append({"severity": "high", "title": "Negative net movement projected", "description": f"At the recent 30-day average, recorded settlements minus expenses project to ₹{forecast['projected_net_movement']:,.2f} over 30 days. This is not a bank-balance prediction.", "evidence": forecast["method"]})
    if not insights:
        insights.append({"severity": "low", "title": "No high-priority signals found", "description": "The current dataset does not trigger the configured financial insight rules. Continue monitoring reconciliations, failures and expenses.", "evidence": "Current demo data and configured rules"})
    return insights
