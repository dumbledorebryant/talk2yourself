import json
from datetime import datetime
from typing import Optional

import structlog
from kerykeion import AstrologicalSubject
from openai import AsyncOpenAI
from pydantic import BaseModel

from app.config import settings
from app.skills.base import BaseSkill

logger = structlog.get_logger()


class AstrologyInput(BaseModel):
    birth_date: datetime
    birth_city: str
    birth_country: str
    birth_lat: float
    birth_lon: float
    # Optional question to personalize the LLM interpretation
    question: Optional[str] = None


class AstrologyOutput(BaseModel):
    sun_sign: str
    moon_sign: str
    rising_sign: str
    dominant_element: str
    chart_summary: str      # High-level chart overview
    wellness_insights: str  # Personalized wellness-oriented interpretation


class AstrologySkill(BaseSkill[AstrologyInput, AstrologyOutput]):
    """
    Natal birth chart analysis for mental wellness context.

    Two-stage approach:
    1. Kerykeion computes the birth chart using a local Swiss Ephemeris —
       no external API call needed, works offline, deterministic.
    2. The LLM translates raw chart data into wellness-oriented language,
       personalizing based on the user's question if provided.

    Intentional framing: insights are presented as self-exploration
    prompts, not predictions. Tone is supportive, not deterministic.

    This is a premium feature — callers must verify subscription tier.
    """

    name = "astrology_analysis"

    ELEMENT_MAP = {
        "Aries": "Fire", "Leo": "Fire", "Sagittarius": "Fire",
        "Taurus": "Earth", "Virgo": "Earth", "Capricorn": "Earth",
        "Gemini": "Air", "Libra": "Air", "Aquarius": "Air",
        "Cancer": "Water", "Scorpio": "Water", "Pisces": "Water",
    }

    def __init__(self, openai_client: AsyncOpenAI):
        self._client = openai_client

    async def execute(self, input: AstrologyInput) -> AstrologyOutput:
        # ── Stage 1: Compute chart via Kerykeion ─────────────────────────────
        subject = AstrologicalSubject(
            name="User",
            year=input.birth_date.year,
            month=input.birth_date.month,
            day=input.birth_date.day,
            hour=input.birth_date.hour,
            minute=input.birth_date.minute,
            city=input.birth_city,
            nation=input.birth_country,
            lat=input.birth_lat,
            lng=input.birth_lon,
        )

        chart_data = {
            "sun": subject.sun.sign,
            "moon": subject.moon.sign,
            "rising": subject.first_house.sign,
            "mercury": subject.mercury.sign,
            "venus": subject.venus.sign,
            "mars": subject.mars.sign,
        }

        element_counts = self._count_elements(chart_data)
        dominant_element = max(element_counts, key=element_counts.get)

        logger.info(
            "birth_chart_computed",
            sun=chart_data["sun"],
            moon=chart_data["moon"],
            rising=chart_data["rising"],
            dominant=dominant_element,
        )

        # ── Stage 2: LLM wellness interpretation ─────────────────────────────
        prompt = f"""You are a compassionate astrology-informed wellness guide.

Given this natal chart, provide gentle mental wellness insights.
Always emphasize that astrology is one lens of self-exploration — not prediction or diagnosis.
Tone: warm, strengths-based, non-deterministic.

Chart Data: {json.dumps(chart_data)}
Dominant Element: {dominant_element}
{f'User question: {input.question}' if input.question else ''}

Return a JSON object:
- "chart_summary": string — 3–4 sentence overview of the chart personality themes
- "wellness_insights": string — 4–5 sentences connecting the chart to emotional
  wellbeing patterns and practical self-care suggestions

JSON only."""

        response = await self._client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
            response_format={"type": "json_object"},
        )

        llm_output = json.loads(response.choices[0].message.content)

        return AstrologyOutput(
            sun_sign=chart_data["sun"],
            moon_sign=chart_data["moon"],
            rising_sign=chart_data["rising"],
            dominant_element=dominant_element,
            chart_summary=llm_output["chart_summary"],
            wellness_insights=llm_output["wellness_insights"],
        )

    def _count_elements(self, chart_data: dict) -> dict[str, int]:
        counts: dict[str, int] = {"Fire": 0, "Earth": 0, "Air": 0, "Water": 0}
        for sign in chart_data.values():
            element = self.ELEMENT_MAP.get(sign)
            if element:
                counts[element] += 1
        return counts
