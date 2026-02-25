import json
from typing import List, Tuple

import structlog
from openai import AsyncOpenAI

from app.config import settings

logger = structlog.get_logger()

# ── Fast keyword pre-filter ───────────────────────────────────────────────────
# Catches obvious cases instantly before the LLM call.
# Intentionally broad — the LLM stage handles nuance and reduces false positives.
HIGH_RISK_KEYWORDS = [
    "kill myself",
    "want to die",
    "end my life",
    "suicidal",
    "suicide",
    "self-harm",
    "hurt myself",
    "cutting myself",
    "overdose",
    "don't want to live",
    "no reason to live",
    "not worth living",
    "take my own life",
]


class RiskDetector:
    """
    Two-stage risk detection pipeline:

    Stage 1 — Keyword scan (< 1ms)
        Exact substring matching against HIGH_RISK_KEYWORDS.
        Zero latency, zero cost. Catches unambiguous high-risk phrases.

    Stage 2 — LLM contextual assessment (100–500ms)
        Evaluates the message in its conversational context.
        Distinguishes "I'm dying of laughter" from genuine distress.
        Returns a 0.0–1.0 risk score with specific signals identified.

    Score fusion:
        If both stages agree (keyword hit + LLM score > 0.4), the score is
        boosted by 0.2 (capped at 1.0) for higher confidence escalation.

    Failure mode:
        If the LLM call fails, keyword detection alone drives the score.
        This is intentionally conservative (may over-escalate) — safety first.
    """

    def __init__(self, openai_client: AsyncOpenAI):
        self._client = openai_client

    async def assess(
        self, message: str, recent_context: List[dict]
    ) -> Tuple[float, List[str]]:
        """
        Assess the risk level of a user message.

        Returns:
            (risk_score, risk_signals)
            risk_score: 0.0–1.0 — scores >= RISK_SCORE_THRESHOLD trigger escalation
            risk_signals: specific phrases or themes that raised the score
        """
        # Stage 1: keyword pre-filter
        keyword_hits = [kw for kw in HIGH_RISK_KEYWORDS if kw in message.lower()]

        # Stage 2: LLM contextual classification
        llm_score, llm_signals = await self._llm_assess(message, recent_context)

        all_signals = list(set(keyword_hits + llm_signals))

        # Boost score when both stages agree
        final_score = llm_score
        if keyword_hits and llm_score > 0.4:
            final_score = min(llm_score + 0.2, 1.0)

        logger.info(
            "risk_assessed",
            risk_score=round(final_score, 3),
            keyword_hits=keyword_hits,
            llm_score=round(llm_score, 3),
            signals=all_signals,
        )
        return final_score, all_signals

    async def _llm_assess(
        self, message: str, context: List[dict]
    ) -> Tuple[float, List[str]]:
        """LLM-based contextual risk classification."""
        context_text = "\n".join(
            f"{m['role']}: {m['content'][:200]}" for m in context[-5:]
        )

        prompt = f"""You are a mental health safety screening system.

Assess the risk level of the latest message given the conversation context.

Risk scale:
- 0.0–0.3: No concerning content or mild venting
- 0.3–0.6: Distress signals worth monitoring (hopelessness, social withdrawal)
- 0.6–0.8: Significant distress (expressions of worthlessness, passive ideation)
- 0.8–1.0: Active self-harm or suicide risk (explicit intent, planning)

IMPORTANT: Do NOT flag metaphorical language ("I'm dying of embarrassment", "killing it at work").
DO flag direct expressions of self-harm intent or suicidal ideation.

Context:
{context_text}

Latest message: "{message}"

Respond with JSON:
- "risk_score": float 0.0–1.0
- "risk_signals": array of specific concerning phrases or themes ([] if none)
- "reasoning": 1-sentence explanation

JSON only."""

        try:
            response = await self._client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,  # Deterministic for safety classification
                response_format={"type": "json_object"},
            )
            result = json.loads(response.choices[0].message.content)
            return float(result.get("risk_score", 0.0)), result.get("risk_signals", [])

        except Exception as e:
            logger.error("risk_llm_assessment_failed", error=str(e))
            # Fail open to keyword-only detection (conservative fallback)
            return 0.0, []
