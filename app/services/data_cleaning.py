"""
Step (a) of the pipeline: Data Cleaning.

Takes the raw rows parsed from the uploaded CSV and normalises them:
 - dates -> ISO 8601 (YYYY-MM-DD), handling both DD-MM-YYYY and YYYY/MM/DD
 - amount -> strips currency symbols (e.g. "$"), coerces to float
 - currency -> uppercased, stripped
 - status -> uppercased
 - category -> blank/missing becomes 'Uncategorised'
 - exact duplicate rows are removed
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

DATE_FORMATS = ("%d-%m-%Y", "%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y")

AMOUNT_STRIP_RE = re.compile(r"[^\d.\-]")


@dataclass
class CleanedRow:
    txn_id: str | None
    date: str  # ISO 8601
    merchant: str
    amount: float
    currency: str
    status: str
    category: str  # 'Uncategorised' if missing
    account_id: str
    notes: str | None
    needs_llm_category: bool = False


@dataclass
class CleaningReport:
    rows: list[CleanedRow] = field(default_factory=list)
    raw_row_count: int = 0
    duplicate_rows_removed: int = 0
    rows_with_parse_issues: list[dict] = field(default_factory=list)


def normalise_date(raw: str) -> str:
    """Parse a date in any of the known dirty formats and return ISO 8601."""
    raw = (raw or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date format: {raw!r}")


def normalise_amount(raw: str) -> float:
    """Strip currency symbols (e.g. '$') and whitespace, return a float."""
    raw = (raw or "").strip()
    cleaned = AMOUNT_STRIP_RE.sub("", raw)
    if not cleaned:
        raise ValueError(f"Unparseable amount: {raw!r}")
    return round(float(cleaned), 2)


def normalise_currency(raw: str) -> str:
    return (raw or "").strip().upper()


def normalise_status(raw: str) -> str:
    return (raw or "").strip().upper()


def normalise_category(raw: str | None) -> str:
    raw = (raw or "").strip()
    return raw if raw else "Uncategorised"


def clean_rows(raw_rows: list[dict]) -> CleaningReport:
    """
    Clean a list of raw CSV dict-rows (as produced by csv.DictReader).

    Exact duplicate rows (identical on every original field) are dropped,
    keeping the first occurrence. Rows that fail to parse (bad date/amount)
    are recorded in `rows_with_parse_issues` and skipped, rather than
    crashing the whole job over a handful of dirty rows.
    """
    report = CleaningReport(raw_row_count=len(raw_rows))
    seen_signatures: set[tuple] = set()

    for raw in raw_rows:
        signature = tuple((raw.get(k) or "").strip() for k in sorted(raw.keys()))
        if signature in seen_signatures:
            report.duplicate_rows_removed += 1
            continue
        seen_signatures.add(signature)

        try:
            date_iso = normalise_date(raw.get("date", ""))
            amount = normalise_amount(raw.get("amount", ""))
        except ValueError as exc:
            report.rows_with_parse_issues.append({"row": raw, "error": str(exc)})
            continue

        category = normalise_category(raw.get("category"))
        txn_id = (raw.get("txn_id") or "").strip() or None

        report.rows.append(
            CleanedRow(
                txn_id=txn_id,
                date=date_iso,
                merchant=(raw.get("merchant") or "").strip(),
                amount=amount,
                currency=normalise_currency(raw.get("currency", "")),
                status=normalise_status(raw.get("status", "")),
                category=category,
                account_id=(raw.get("account_id") or "").strip(),
                notes=(raw.get("notes") or "").strip() or None,
                needs_llm_category=(category == "Uncategorised"),
            )
        )

    return report
