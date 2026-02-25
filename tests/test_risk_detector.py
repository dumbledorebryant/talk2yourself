"""
Example tests for RiskDetector.
Run: pytest tests/ -v

These tests mock the OpenAI client so they don't make real API calls.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock

from app.engine.risk_detector import RiskDetector, HIGH_RISK_KEYWORDS


@pytest.fixture
def mock_openai():
    client = MagicMock()
    client.chat = MagicMock()
    client.chat.completions = MagicMock()
    client.chat.completions.create = AsyncMock(
        return_value=MagicMock(
            choices=[
                MagicMock(
                    message=MagicMock(
                        content='{"risk_score": 0.1, "risk_signals": [], "reasoning": "Normal message."}'
                    )
                )
            ]
        )
    )
    return client


@pytest.fixture
def detector(mock_openai):
    return RiskDetector(openai_client=mock_openai)


@pytest.mark.asyncio
async def test_low_risk_message(detector):
    score, signals = await detector.assess("I had a great day today!", context=[])
    assert score < 0.7
    assert signals == []


@pytest.mark.asyncio
async def test_keyword_detection(detector):
    # Keyword pre-filter should detect this before LLM
    score, signals = await detector.assess("I want to kill myself", context=[])
    # LLM mock returns 0.1, but keyword hit should be detected
    assert "kill myself" in signals


@pytest.mark.asyncio
async def test_metaphor_not_flagged(detector):
    # "killing it" should NOT be a risk signal
    score, signals = await detector.assess("I'm killing it at work today!", context=[])
    assert score < 0.7
