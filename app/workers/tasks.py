"""
The core Celery task: executes the full processing pipeline for one job,
in the order mandated by the assignment:

  a) Data Cleaning
  b) Anomaly Detection
  c) LLM Classification (batched, only for rows missing a category)
  d) LLM Narrative Summary (single call)
  e) Retry Logic (handled inside app.services.llm_client; this task just
     reacts to the llm_failed flags it gets back)
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import datetime

from app.db.session import db_session
from app.models import Job, JobStatus, JobSummary, Transaction
from app.services.aggregation import compute_stats
from app.services.anomaly_detection import detect_anomalies
from app.services.data_cleaning import clean_rows
from app.services.llm_client import classify_transactions_batch, generate_narrative_summary
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

CLASSIFICATION_BATCH_SIZE = 20


@celery_app.task(name="process_transaction_job", bind=True, max_retries=0)
def process_transaction_job(self, job_id: str, csv_content: str) -> dict:
    with db_session() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job is None:
            logger.error("Job %s not found - aborting task.", job_id)
            return {"status": "failed", "reason": "job not found"}

        job.status = JobStatus.PROCESSING
        job.started_at = datetime.utcnow()
        db.flush()

    try:
        _run_pipeline(job_id, csv_content)
        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            job.status = JobStatus.COMPLETED
            job.completed_at = datetime.utcnow()
        return {"status": "completed", "job_id": job_id}

    except Exception as exc:  # noqa: BLE001
        logger.exception("Job %s failed with an unhandled error.", job_id)
        with db_session() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if job:
                job.status = JobStatus.FAILED
                job.error_message = str(exc)[:2000]
                job.completed_at = datetime.utcnow()
        return {"status": "failed", "job_id": job_id, "error": str(exc)}


def _run_pipeline(job_id: str, csv_content: str) -> None:
    # --- Parse raw CSV ---
    reader = csv.DictReader(io.StringIO(csv_content))
    raw_rows = list(reader)

    # --- (a) Data Cleaning ---
    cleaning_report = clean_rows(raw_rows)
    rows = cleaning_report.rows

    if cleaning_report.rows_with_parse_issues:
        logger.warning(
            "Job %s: skipped %d row(s) with unparseable date/amount.",
            job_id,
            len(cleaning_report.rows_with_parse_issues),
        )

    # --- (b) Anomaly Detection ---
    anomaly_results = detect_anomalies(rows)

    # --- (c) LLM Classification (batched, only rows missing category) ---
    needs_category_idx = [i for i, r in enumerate(rows) if r.needs_llm_category]
    llm_category_map: dict[int, str] = {}
    llm_failed_idx: set[int] = set()

    for start in range(0, len(needs_category_idx), CLASSIFICATION_BATCH_SIZE):
        batch_idx = needs_category_idx[start : start + CLASSIFICATION_BATCH_SIZE]
        batch_payload = [
            {
                "merchant": rows[i].merchant,
                "amount": rows[i].amount,
                "currency": rows[i].currency,
                "notes": rows[i].notes,
            }
            for i in batch_idx
        ]
        results, llm_failed = classify_transactions_batch(batch_payload)
        for item in results:
            local_idx = item.get("index")
            if local_idx is None or not (0 <= local_idx < len(batch_idx)):
                continue
            global_idx = batch_idx[local_idx]
            llm_category_map[global_idx] = item["category"]
            if llm_failed:
                llm_failed_idx.add(global_idx)

    # --- Persist cleaned + annotated transactions ---
    with db_session() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        job.row_count_raw = cleaning_report.raw_row_count
        job.row_count_clean = len(rows)

        for idx, row in enumerate(rows):
            anomaly = anomaly_results[idx]
            assigned_category = row.category
            llm_cat = llm_category_map.get(idx)
            failed = idx in llm_failed_idx

            if row.needs_llm_category and llm_cat:
                assigned_category = llm_cat

            db.add(
                Transaction(
                    job_id=job.id,
                    txn_id=row.txn_id,
                    date=row.date,
                    merchant=row.merchant,
                    amount=row.amount,
                    currency=row.currency,
                    status=row.status,
                    category=assigned_category,
                    account_id=row.account_id,
                    notes=row.notes,
                    is_anomaly=anomaly.is_anomaly,
                    anomaly_reason="; ".join(anomaly.reasons) if anomaly.reasons else None,
                    llm_category=llm_cat if row.needs_llm_category else None,
                    llm_raw_response=None,
                    llm_failed=failed,
                )
            )

    # --- (d) LLM Narrative Summary (single call, fed with final categories) ---
    with db_session() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        final_rows_for_stats = []
        for t in job.transactions:
            final_rows_for_stats.append(
                type("Row", (), {"amount": float(t.amount), "currency": t.currency, "merchant": t.merchant, "category": t.category})()
            )
        anomaly_count = sum(1 for t in job.transactions if t.is_anomaly)
        stats = compute_stats(final_rows_for_stats, anomaly_count)

    summary_result, summary_llm_failed = generate_narrative_summary(stats)

    with db_session() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        db.add(
            JobSummary(
                job_id=job.id,
                total_spend_inr=stats["total_spend_inr"],
                total_spend_usd=stats["total_spend_usd"],
                top_merchants=stats["top_merchants"],
                category_breakdown={item["category"]: item for item in stats["category_breakdown"]},
                anomaly_count=stats["anomaly_count"],
                narrative=summary_result["narrative"],
                risk_level=summary_result["risk_level"],
                llm_summary_failed=int(summary_llm_failed),
            )
        )
