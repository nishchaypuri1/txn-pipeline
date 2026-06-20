import uuid

from pydantic import BaseModel, ConfigDict


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    txn_id: str | None
    date: str
    merchant: str
    amount: float
    currency: str
    status: str
    category: str
    account_id: str
    notes: str | None
    is_anomaly: bool
    anomaly_reason: str | None
    llm_category: str | None
    llm_failed: bool


class AnomalyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    txn_id: str | None
    merchant: str
    amount: float
    currency: str
    account_id: str
    anomaly_reason: str | None


class CategoryBreakdownItem(BaseModel):
    category: str
    total_amount: float
    transaction_count: int


class JobNarrativeSummary(BaseModel):
    total_spend_inr: float
    total_spend_usd: float
    top_merchants: list[dict]
    anomaly_count: int
    narrative: str | None
    risk_level: str
    llm_summary_failed: bool


class JobResultsResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    transactions: list[TransactionOut]
    anomalies: list[AnomalyOut]
    category_breakdown: list[CategoryBreakdownItem]
    summary: JobNarrativeSummary | None
