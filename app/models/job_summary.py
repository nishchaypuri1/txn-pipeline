import uuid

from sqlalchemy import ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class JobSummary(Base):
    __tablename__ = "job_summaries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    total_spend_inr: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    total_spend_usd: Mapped[float] = mapped_column(Numeric(14, 2), default=0)
    top_merchants: Mapped[list] = mapped_column(JSONB, default=list)
    category_breakdown: Mapped[dict] = mapped_column(JSONB, default=dict)
    anomaly_count: Mapped[int] = mapped_column(Integer, default=0)
    narrative: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk_level: Mapped[str] = mapped_column(String(16), default="low")
    llm_summary_failed: Mapped[bool] = mapped_column(Integer, default=0)

    job: Mapped["Job"] = relationship(back_populates="summary")
