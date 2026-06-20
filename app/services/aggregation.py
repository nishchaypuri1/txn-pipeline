"""
Aggregation helpers: per-category spend breakdown, total spend by currency,
and top merchants — feeds both the LLM narrative prompt and the
JobSummary row directly.
"""
from __future__ import annotations

from collections import Counter, defaultdict

from app.services.data_cleaning import CleanedRow


def compute_stats(rows: list[CleanedRow], anomaly_count: int) -> dict:
    total_spend_inr = sum(r.amount for r in rows if r.currency == "INR")
    total_spend_usd = sum(r.amount for r in rows if r.currency == "USD")

    merchant_totals: dict[str, float] = defaultdict(float)
    merchant_counts: Counter = Counter()
    for r in rows:
        merchant_totals[r.merchant] += r.amount
        merchant_counts[r.merchant] += 1

    top_merchants = [
        {"merchant": m, "total_amount": round(merchant_totals[m], 2), "transaction_count": merchant_counts[m]}
        for m in sorted(merchant_totals, key=lambda m: merchant_totals[m], reverse=True)[:3]
    ]

    category_totals: dict[str, float] = defaultdict(float)
    category_counts: Counter = Counter()
    for r in rows:
        category_totals[r.category] += r.amount
        category_counts[r.category] += 1

    category_breakdown = [
        {"category": c, "total_amount": round(category_totals[c], 2), "transaction_count": category_counts[c]}
        for c in sorted(category_totals, key=lambda c: category_totals[c], reverse=True)
    ]

    return {
        "total_spend_inr": round(total_spend_inr, 2),
        "total_spend_usd": round(total_spend_usd, 2),
        "top_merchants": top_merchants,
        "anomaly_count": anomaly_count,
        "category_breakdown": category_breakdown,
    }
