import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.models.conversation import MessageRole


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=5000)
    # Pass an existing conversation_id to continue a session.
    # Omit to start a new conversation.
    conversation_id: Optional[uuid.UUID] = None


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    emotion_label: Optional[str] = None
    risk_score: Optional[float] = None
    triggered_skills: Optional[list[str]] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatResponse(BaseModel):
    conversation_id: uuid.UUID
    message: MessageResponse
    # True when the EscalationSkill was triggered for this turn
    escalated: bool = False
    # Emotion distribution (populated when EmotionAnalysisSkill ran)
    emotions: Optional[dict[str, float]] = None


class ConversationSummary(BaseModel):
    id: uuid.UUID
    title: Optional[str]
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
