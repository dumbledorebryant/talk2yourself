import json

import structlog
from openai import AsyncOpenAI

from app.config import settings
from app.models.emotion import EmotionRecord
from app.schemas.emotion import EmotionAnalysisInput, EmotionAnalysisOutput
from app.skills.base import BaseSkill
from app.tools.database import DatabaseTool

logger = structlog.get_logger()


class EmotionAnalysisSkill(BaseSkill[EmotionAnalysisInput, EmotionAnalysisOutput]):
    """
    Classifies the emotional content of a conversation window.

    Uses structured JSON output from the LLM to produce a scored emotion
    distribution across a fixed label set, plus a narrative summary.

    Results are persisted as EmotionRecord rows for:
    - 30-day trend analysis in the monthly report
    - Counselor dashboard review
    - Risk signal tracking over time
    """

    name = "analyze_emotion"

    # Fixed label set keeps downstream consumers predictable
    EMOTION_LABELS = [
        "joy", "sadness", "anger", "fear", "disgust",
        "surprise", "anxiety", "loneliness", "neutral",
    ]

    def __init__(self, db: DatabaseTool, openai_client: AsyncOpenAI):
        self._db = db
        self._client = openai_client

    async def execute(self, input: EmotionAnalysisInput) -> EmotionAnalysisOutput:
        messages_text = self._format_messages(input.messages)

        prompt = f"""Analyze the emotional content of this conversation excerpt.

Emotion labels to use: {', '.join(self.EMOTION_LABELS)}

Return a JSON object with exactly these fields:
- "primary_emotion": string — the dominant emotion from the label set above
- "confidence": float 0.0–1.0 — confidence in the primary classification
- "emotion_scores": object mapping every label to a score 0.0–1.0
- "analysis_summary": string — 2–3 sentence narrative of the emotional state
- "risk_signals": array of strings — concerning phrases or themes found ([] if none)

Conversation:
{messages_text}

JSON only. No markdown."""

        response = await self._client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,  # Low temperature for consistent structured output
            response_format={"type": "json_object"},
        )

        raw = json.loads(response.choices[0].message.content)
        output = EmotionAnalysisOutput(**raw)

        # Persist for historical trend analysis
        record = EmotionRecord(
            user_id=input.user_id,
            conversation_id=input.conversation_id,
            primary_emotion=output.primary_emotion,
            confidence=output.confidence,
            emotion_scores=output.emotion_scores,
            analysis_summary=output.analysis_summary,
            risk_signals=output.risk_signals,
        )
        await self._db.create(record)

        logger.info(
            "emotion_analyzed",
            user_id=str(input.user_id),
            primary_emotion=output.primary_emotion,
            confidence=output.confidence,
            risk_signals=output.risk_signals,
        )
        return output

    def _format_messages(self, messages: list[dict]) -> str:
        # Use the last 10 messages to keep the prompt focused
        recent = messages[-10:]
        return "\n".join(f"{m['role'].upper()}: {m['content']}" for m in recent)
