"""
API routes:
  POST /jobs/upload         - accept CSV, create Job, enqueue task
  GET  /jobs/{job_id}/status - poll job status (+ summary preview if done)
  GET  /jobs/{job_id}/results - full structured output
  GET  /jobs                 - list jobs, filterable by ?status=
"""
from __future__ import annotations

import csv
import io
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import Job, JobStatus, Transaction
from app.schemas.job import (
    JobCreateResponse,
    JobListItem,
    JobListResponse,
    JobStatusResponse,
    JobSummaryPreview,
)
from app.schemas.results import (
    AnomalyOut,
    CategoryBreakdownItem,
    JobNarrativeSummary,
    JobResultsResponse,
    TransactionOut,
)
from app.workers.tasks import process_transaction_job

router = APIRouter(prefix="/jobs", tags=["jobs"])

REQUIRED_COLUMNS = {
    "txn_id", "date", "merchant", "amount", "currency",
    "status", "category", "account_id", "notes",
}


@router.post("/upload", response_model=JobCreateResponse, status_code=status.HTTP_201_CREATED)
async def upload_job(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are accepted.")

    raw_bytes = await file.read()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds the {settings.max_upload_mb}MB upload limit.",
        )

    try:
        csv_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="File is not valid UTF-8 text.")

    reader = csv.DictReader(io.StringIO(csv_text))
    if reader.fieldnames is None:
        raise HTTPException(status_code=400, detail="CSV has no header row.")

    missing = REQUIRED_COLUMNS - set(reader.fieldnames)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"CSV is missing required column(s): {sorted(missing)}",
        )

    raw_rows = list(reader)
    if not raw_rows:
        raise HTTPException(status_code=400, detail="CSV has a header but no data rows.")

    job = Job(
        filename=file.filename,
        status=JobStatus.PENDING,
        row_count_raw=len(raw_rows),
        row_count_clean=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    process_transaction_job.delay(str(job.id), csv_text)

    return JobCreateResponse(
        job_id=job.id,
        status=job.status.value,
        filename=job.filename,
        row_count_raw=job.row_count_raw,
    )


@router.get("/{job_id}/status", response_model=JobStatusResponse)
def get_job_status(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    summary_preview = None
    if job.status == JobStatus.COMPLETED and job.summary:
        summary_preview = JobSummaryPreview(
            total_transactions=job.row_count_clean,
            anomaly_count=job.summary.anomaly_count,
            risk_level=job.summary.risk_level,
            total_spend_inr=float(job.summary.total_spend_inr),
            total_spend_usd=float(job.summary.total_spend_usd),
        )

    return JobStatusResponse(
        job_id=job.id,
        status=job.status.value,
        filename=job.filename,
        row_count_raw=job.row_count_raw,
        row_count_clean=job.row_count_clean,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        summary=summary_preview,
    )


@router.get("/{job_id}/results", response_model=JobResultsResponse)
def get_job_results(job_id: uuid.UUID, db: Session = Depends(get_db)):
    job = db.query(Job).filter(Job.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")

    if job.status != JobStatus.COMPLETED:
        raise HTTPException(
            status_code=409,
            detail=f"Job is not completed yet (current status: {job.status.value}).",
        )

    transactions = db.query(Transaction).filter(Transaction.job_id == job.id).all()
    anomalies = [t for t in transactions if t.is_anomaly]

    category_breakdown_map: dict[str, dict] = {}
    for t in transactions:
        entry = category_breakdown_map.setdefault(
            t.category, {"category": t.category, "total_amount": 0.0, "transaction_count": 0}
        )
        entry["total_amount"] = round(entry["total_amount"] + float(t.amount), 2)
        entry["transaction_count"] += 1

    summary_out = None
    if job.summary:
        summary_out = JobNarrativeSummary(
            total_spend_inr=float(job.summary.total_spend_inr),
            total_spend_usd=float(job.summary.total_spend_usd),
            top_merchants=job.summary.top_merchants or [],
            anomaly_count=job.summary.anomaly_count,
            narrative=job.summary.narrative,
            risk_level=job.summary.risk_level,
            llm_summary_failed=bool(job.summary.llm_summary_failed),
        )

    return JobResultsResponse(
        job_id=job.id,
        status=job.status.value,
        transactions=[TransactionOut.model_validate(t) for t in transactions],
        anomalies=[AnomalyOut.model_validate(t) for t in anomalies],
        category_breakdown=[CategoryBreakdownItem(**v) for v in category_breakdown_map.values()],
        summary=summary_out,
    )


@router.get("", response_model=JobListResponse)
def list_jobs(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    query = db.query(Job)
    if status_filter:
        valid_statuses = {s.value for s in JobStatus}
        if status_filter not in valid_statuses:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status filter. Must be one of: {sorted(valid_statuses)}",
            )
        query = query.filter(Job.status == status_filter)

    jobs = query.order_by(Job.created_at.desc()).all()
    items = [
        JobListItem(
            job_id=j.id,
            filename=j.filename,
            status=j.status.value,
            row_count_raw=j.row_count_raw,
            row_count_clean=j.row_count_clean,
            created_at=j.created_at,
        )
        for j in jobs
    ]
    return JobListResponse(total=len(items), jobs=items)
