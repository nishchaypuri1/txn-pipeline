import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class JobCreateResponse(BaseModel):
    """Returned immediately by POST /jobs/upload."""

    job_id: uuid.UUID
    status: str
    filename: str
    row_count_raw: int


class JobSummaryPreview(BaseModel):
    """Lightweight stats shown inline on the status endpoint once completed."""

    total_transactions: int
    anomaly_count: int
    risk_level: str
    total_spend_inr: float
    total_spend_usd: float


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: uuid.UUID
    status: str
    filename: str
    row_count_raw: int
    row_count_clean: int
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_message: str | None = None
    summary: JobSummaryPreview | None = None


class JobListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: uuid.UUID
    filename: str
    status: str
    row_count_raw: int
    row_count_clean: int
    created_at: datetime


class JobListResponse(BaseModel):
    total: int
    jobs: list[JobListItem]
