from typing import List

import structlog

logger = structlog.get_logger()

# Skill name constants — kept here as single source of truth
SKILL_ANALYZE_EMOTION = "analyze_emotion"
SKILL_ASTROLOGY = "astrology_analysis"
SKILL_ESCALATE = "escalate_to_human"

# Run emotion analysis every N user messages to avoid per-message LLM overhead
EMOTION_ANALYSIS_INTERVAL = 5

# Keyword triggers for astrology skill
ASTROLOGY_KEYWORDS = [
    "birth chart", "astrology", "zodiac", "star sign", "horoscope",
    "natal chart", "ascendant", "rising sign", "moon sign", "sun sign",
]


class SkillRouter:
    """
    Rule-based router that decides which Skills to invoke after each chat turn.

    Design: Deliberately rule-based, NOT LLM-based.
    - Deterministic: same inputs → same routing decision every time.
    - Zero latency: no additional LLM call in the hot path.
    - Transparent: routing logic is readable code, not a black box.

    Routing rules (in priority order):
    1. Escalation: if risk_score >= threshold → escalate, skip all other skills.
    2. Emotion analysis: every EMOTION_ANALYSIS_INTERVAL user messages.
    3. Astrology: if user message contains astrology keywords (premium gate
       enforced by the API layer, not here).
    """

    def get_triggered_skills(
        self,
        user_message: str,
        message_count: int,
        risk_score: float,
    ) -> List[str]:
        """
        Return ordered list of skill names to invoke for this turn.

        Escalation always takes priority and short-circuits other skills
        so the user receives the crisis response immediately.
        """
        from app.config import settings

        if risk_score >= settings.RISK_SCORE_THRESHOLD:
            logger.warning(
                "skill_router_escalation",
                risk_score=risk_score,
                threshold=settings.RISK_SCORE_THRESHOLD,
            )
            return [SKILL_ESCALATE]

        skills: List[str] = []

        if self._should_analyze_emotion(message_count):
            skills.append(SKILL_ANALYZE_EMOTION)
            logger.debug("skill_triggered", skill=SKILL_ANALYZE_EMOTION, message_count=message_count)

        if self._should_run_astrology(user_message):
            skills.append(SKILL_ASTROLOGY)
            logger.debug("skill_triggered", skill=SKILL_ASTROLOGY)

        return skills

    def _should_analyze_emotion(self, message_count: int) -> bool:
        # message_count == 0 guard: don't trigger on the very first message
        return message_count > 0 and message_count % EMOTION_ANALYSIS_INTERVAL == 0

    def _should_run_astrology(self, message: str) -> bool:
        message_lower = message.lower()
        return any(kw in message_lower for kw in ASTROLOGY_KEYWORDS)
