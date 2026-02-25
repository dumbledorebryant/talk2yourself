"""Tests for SkillRouter routing logic."""
import pytest

from app.engine.skill_router import (
    SKILL_ANALYZE_EMOTION,
    SKILL_ASTROLOGY,
    SKILL_ESCALATE,
    SkillRouter,
)


@pytest.fixture
def router():
    return SkillRouter()


def test_escalation_takes_priority(router, monkeypatch):
    monkeypatch.setattr("app.config.settings.RISK_SCORE_THRESHOLD", 0.7)
    skills = router.get_triggered_skills("I want to die", message_count=10, risk_score=0.9)
    assert skills == [SKILL_ESCALATE]


def test_emotion_analysis_triggered_on_interval(router, monkeypatch):
    monkeypatch.setattr("app.config.settings.RISK_SCORE_THRESHOLD", 0.7)
    skills = router.get_triggered_skills("How are you?", message_count=5, risk_score=0.0)
    assert SKILL_ANALYZE_EMOTION in skills
    assert SKILL_ESCALATE not in skills


def test_emotion_analysis_not_triggered_off_interval(router, monkeypatch):
    monkeypatch.setattr("app.config.settings.RISK_SCORE_THRESHOLD", 0.7)
    skills = router.get_triggered_skills("Hello", message_count=3, risk_score=0.0)
    assert SKILL_ANALYZE_EMOTION not in skills


def test_astrology_triggered_by_keyword(router, monkeypatch):
    monkeypatch.setattr("app.config.settings.RISK_SCORE_THRESHOLD", 0.7)
    skills = router.get_triggered_skills(
        "What does my birth chart say about me?", message_count=3, risk_score=0.0
    )
    assert SKILL_ASTROLOGY in skills
