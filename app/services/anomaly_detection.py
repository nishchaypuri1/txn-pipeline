"""
Step (b) of the pipeline: Anomaly Detection.

Two independent rules are applied, and a row can be flagged by either
or both (reasons are concatenated):

 1. Statistical outlier: amount > 3x the median amount for that
    transaction's account_id (median computed over the cleaned rows of
    this job only, per the assignment's scope).
 2. Domestic-only currency mismatch: currency is USD but the merchant is
    a domestic-only brand (Swiggy, Ola, IRCTC, configurable).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from statistics import median

from app.core.config import settings
from app.services.data_cleaning import CleanedRow


@dataclass
class AnomalyResult:
    is_anomaly: bool
    reasons: list[str]


def _median_by_account(rows: list[CleanedRow]) -> dict[str, float]:
    amounts_by_account: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        amounts_by_account[row.account_id].append(row.amount)
    return {acc: median(amts) for acc, amts in amounts_by_account.items()}


def detect_anomalies(rows: list[CleanedRow]) -> dict[int, AnomalyResult]:
    """
    Returns a mapping of row index (position in `rows`) -> AnomalyResult.
    Only anomalous rows are flagged True; all others map to is_anomaly=False.
    """
    medians = _median_by_account(rows)
    results: dict[int, AnomalyResult] = {}

    for idx, row in enumerate(rows):
        reasons: list[str] = []

        account_median = medians.get(row.account_id, 0)
        if account_median > 0 and row.amount > 3 * account_median:
            reasons.append(
                f"Amount {row.amount} exceeds 3x account median "
                f"({round(account_median, 2)}) for {row.account_id}"
            )

        if row.currency == "USD" and row.merchant in settings.domestic_only_merchants:
            reasons.append(
                f"Currency USD used with domestic-only merchant '{row.merchant}'"
            )

        results[idx] = AnomalyResult(is_anomaly=bool(reasons), reasons=reasons)

    return results
