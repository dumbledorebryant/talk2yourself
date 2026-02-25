import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class EmotionRecord(Base):
    """
    Persisted output of the EmotionAnalysisSkill for a conversation window.

    Stored separately from messages for two reasons:
    1. Efficient aggregation queries for the 30-day report.
    2. Counselors can review emotion trends independently of raw transcripts.
    """

    __tablename__ = "emotion_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Primary classified emotion (joy, sadness, anger, fear, anxiety, …)
    primary_emotion: Mapped[str] = mapped_column(String(50), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    # Full probability distribution across all emotion categories
    emotion_scores: Mapped[dict] = mapped_column(JSON, nullable=False)

    # LLM-generated 2–3 sentence narrative of the emotional state
    analysis_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Concerning phrases or themes identified ([] if none)
    risk_signals: Mapped[list | None] = mapped_column(JSON, nullable=True)

    analyzed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    user: Mapped["User"] = relationship(back_populates="emotion_records")
