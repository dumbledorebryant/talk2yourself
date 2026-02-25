import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class EmotionAnalysisInput(BaseModel):
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    # Recent message dicts: [{"role": "user"|"assistant", "content": "..."}]
    messages: list[dict]


class EmotionAnalysisOutput(BaseModel):
    primary_emotion: str
    confidence: float = Field(ge=0.0, le=1.0)
    emotion_scores: dict[str, float]
    analysis_summary: str
    risk_signals: list[str] = []


class EmotionRecordResponse(BaseModel):
    id: uuid.UUID
    primary_emotion: str
    confidence: float
    emotion_scores: dict[str, float]
    analysis_summary: Optional[str]
    analyzed_at: datetime

    model_config = {"from_attributes": True}
