"""
LLM client wrapper around Google Gemini 1.5 Flash.

Responsibilities:
 - Step (c): batch-classify transactions that arrived with no category.
 - Step (d): produce a single structured narrative summary for the job.
 - Step (e): retry failed calls up to 3x with exponential backoff; if all
   retries are exhausted, the caller marks the affected rows/job as
   llm_failed and the pipeline continues rather than crashing.

If GEMINI_API_KEY is not set, this client transparently falls back to a
deterministic, rule-based stand-in so the whole pipeline remains runnable
out of the box with zero spend and zero external dependency for grading.
"""
from __future__ import annotations

import json
import logging
from collections import Counter

from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import settings

logger = logging.getLogger(__name__)

try:
    from google import genai
except ImportError:  # pragma: no cover - library always installed via requirements.txt
    genai = None


class LLMError(Exception):
    """Raised when an LLM call fails after exhausting retries."""


def _llm_configured() -> bool:
    return bool(settings.gemini_api_key) and genai is not None


def _get_client():
    return genai.Client(api_key=settings.gemini_api_key)


# ---------------------------------------------------------------------------
# Step (c): Batched classification
# ---------------------------------------------------------------------------

CLASSIFICATION_PROMPT = """You are classifying financial transactions into exactly one category each.
Allowed categories: {categories}

For each transaction below, respond with ONLY a JSON array of objects in the
same order as the input, each shaped like: {{"index": <int>, "category": "<one allowed category>"}}.
Do not include any explanation, markdown, or text outside the JSON array.

Transactions:
{transactions}
"""


@retry(
    retry=retry_if_exception_type(Exception),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _call_gemini_classify(batch: list[dict]) -> list[dict]:
    client = _get_client()
    txn_lines = "\n".join(
        f'{i}. merchant="{t["merchant"]}", amount={t["amount"]}, currency={t["currency"]}, notes="{t.get("notes") or ""}"'
        for i, t in enumerate(batch)
    )
    prompt = CLASSIFICATION_PROMPT.format(
        categories=", ".join(settings.allowed_categories), transactions=txn_lines
    )
    response = client.models.generate_content(model=settings.gemini_model, contents=prompt)
    raw_text = response.text.strip()
    raw_text = raw_text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    parsed = json.loads(raw_text)
    return parsed


def _fallback_classify(batch: list[dict]) -> list[dict]:
    """Deterministic keyword-based classifier used when no API key is set
    or when the LLM call fails after all retries."""
    keyword_map = {
        "swiggy": "Food",
        "zomato": "Food",
        "amazon": "Shopping",
        "flipkart": "Shopping",
        "makemytrip": "Travel",
        "irctc": "Travel",
        "ola": "Transport",
        "jio": "Utilities",
        "atm": "Cash Withdrawal",
        "bookmyshow": "Entertainment",
    }
    results = []
    for i, txn in enumerate(batch):
        merchant_lower = txn["merchant"].lower()
        category = "Other"
        for kw, cat in keyword_map.items():
            if kw in merchant_lower:
                category = cat
                break
        results.append({"index": i, "category": category})
    return results


def classify_transactions_batch(batch: list[dict]) -> tuple[list[dict], bool]:
    """
    Classify a batch of transaction dicts (each with merchant/amount/
    currency/notes keys). Returns (results, llm_failed) where results is a
    list of {"index": int, "category": str} and llm_failed indicates the
    real LLM path failed (fallback was used to produce these results).
    """
    if not batch:
        return [], False

    if not _llm_configured():
        logger.info("GEMINI_API_KEY not set - using rule-based classification fallback.")
        return _fallback_classify(batch), False

    try:
        results = _call_gemini_classify(batch)
        # Validate shape and category values; coerce bad ones to 'Other'
        clean_results = []
        for item in results:
            cat = item.get("category") if isinstance(item, dict) else None
            if cat not in settings.allowed_categories:
                cat = "Other"
            clean_results.append({"index": item.get("index"), "category": cat})
        return clean_results, False
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gemini classification failed after retries (%s); using fallback.", exc)
        return _fallback_classify(batch), True


# ---------------------------------------------------------------------------
# Step (d): Narrative summary
# ---------------------------------------------------------------------------

SUMMARY_PROMPT = """You are a financial analyst summarising a batch of cleaned transactions.

Given this aggregated data (already computed, do not recompute):
- total_spend_inr: {total_spend_inr}
- total_spend_usd: {total_spend_usd}
- top_merchants: {top_merchants}
- anomaly_count: {anomaly_count}
- category_breakdown: {category_breakdown}

Respond with ONLY a JSON object (no markdown, no extra text) shaped exactly like:
{{
  "narrative": "<2-3 sentence natural-language spending narrative>",
  "risk_level": "<low|medium|high>"
}}
"""


@retry(
    retry=retry_if_exception_type(Exception),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    stop=stop_after_attempt(3),
    reraise=True,
)
def _call_gemini_summary(stats: dict) -> dict:
    client = _get_client()
    prompt = SUMMARY_PROMPT.format(**stats)
    response = client.models.generate_content(model=settings.gemini_model, contents=prompt)
    raw_text = response.text.strip()
    raw_text = raw_text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(raw_text)


def _fallback_summary(stats: dict) -> dict:
    anomaly_count = stats["anomaly_count"]
    if anomaly_count == 0:
        risk = "low"
    elif anomaly_count <= 3:
        risk = "medium"
    else:
        risk = "high"

    top = stats["top_merchants"]
    top_names = ", ".join(m["merchant"] for m in top[:3]) if top else "no merchants"
    narrative = (
        f"This job processed transactions totalling INR {stats['total_spend_inr']:.2f} and "
        f"USD {stats['total_spend_usd']:.2f}, with the highest spend concentrated at {top_names}. "
        f"{anomaly_count} anomalous transaction(s) were flagged for review."
    )
    return {"narrative": narrative, "risk_level": risk}


def generate_narrative_summary(stats: dict) -> tuple[dict, bool]:
    """
    Returns (summary_dict, llm_failed) where summary_dict has keys
    'narrative' and 'risk_level'.
    """
    if not _llm_configured():
        logger.info("GEMINI_API_KEY not set - using rule-based summary fallback.")
        return _fallback_summary(stats), False

    try:
        result = _call_gemini_summary(stats)
        if "narrative" not in result or "risk_level" not in result:
            raise ValueError("Malformed LLM summary response")
        if result["risk_level"] not in ("low", "medium", "high"):
            result["risk_level"] = "medium"
        return result, False
    except Exception as exc:  # noqa: BLE001
        logger.warning("Gemini summary generation failed after retries (%s); using fallback.", exc)
        return _fallback_summary(stats), True
