import uuid
from typing import List, Optional

import structlog
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.memory import ChatMemory
from app.engine.risk_detector import RiskDetector
from app.engine.skill_router import (
    SKILL_ANALYZE_EMOTION,
    SKILL_ASTROLOGY,
    SKILL_ESCALATE,
    SkillRouter,
)
from app.models.conversation import MessageRole
from app.models.user import User
from app.schemas.chat import ChatResponse, MessageResponse
from app.schemas.emotion import EmotionAnalysisInput
from app.skills.astrology import AstrologyInput, AstrologySkill
from app.skills.emotion_analysis import EmotionAnalysisSkill
from app.skills.escalation import EscalationInput, EscalationSkill
from app.tools.database import DatabaseTool
from app.tools.vector_store import VectorStoreTool

logger = structlog.get_logger()

SYSTEM_PROMPT = """You are a compassionate mental wellness companion.

Your role:
- Listen actively and respond with genuine empathy
- Help users explore and articulate their feelings
- Offer grounding techniques, breathing exercises, and coping strategies when appropriate
- Celebrate small wins and normalize struggles
- Encourage professional support when patterns suggest it would help

Boundaries (always maintain):
- Do not diagnose any mental health condition
- Do not prescribe or recommend specific medications
- Do not make predictions about the user's future
- If you detect signs of immediate danger, always include crisis resources

Voice: warm, unhurried, non-judgmental. Reflect before redirecting."""


class ChatEngine:
    """
    Central orchestrator for the AI chat experience.

    Request flow per message:
    ┌─────────────────────────────────────────────────────────┐
    │ 1. Get/create conversation                              │
    │ 2. Risk-screen the user message (RiskDetector)          │
    │ 3a. HIGH RISK → EscalationSkill → return crisis resp.  │
    │ 3b. NORMAL   → build LLM context (short + long term)   │
    │             → call LLM for response                     │
    │             → persist user + assistant messages         │
    │             → SkillRouter decides post-turn skills      │
    │             → run EmotionAnalysisSkill / AstrologySkill │
    │             → return ChatResponse                       │
    └─────────────────────────────────────────────────────────┘

    The engine is request-scoped and stateless between calls.
    All state is persisted through DatabaseTool and recovered via ChatMemory.
    """

    def __init__(self, session: AsyncSession, openai_client: AsyncOpenAI):
        self._client = openai_client

        # ── Tool layer ─────────────────────────────────────────────────────
        self._db = DatabaseTool(session)
        self._vector_store = VectorStoreTool(session, openai_client)

        # ── Engine components ──────────────────────────────────────────────
        self._memory = ChatMemory(session, self._vector_store)
        self._risk_detector = RiskDetector(openai_client)
        self._skill_router = SkillRouter()

        # ── Skills ────────────────────────────────────────────────────────
        self._emotion_skill = EmotionAnalysisSkill(self._db, openai_client)
        self._escalation_skill = EscalationSkill(self._db)
        self._astrology_skill = AstrologySkill(openai_client)

    async def chat(
        self,
        user: User,
        message: str,
        conversation_id: Optional[uuid.UUID] = None,
    ) -> ChatResponse:
        """Process a user message and return the AI response."""

        # ── Step 1: Get / create conversation ─────────────────────────────
        conversation = await self._memory.get_or_create_conversation(
            user.id, conversation_id
        )

        # ── Step 2: Risk assessment ────────────────────────────────────────
        # Run BEFORE generating any LLM response so we can short-circuit
        # with a crisis message if risk is detected.
        short_term_ctx = await self._memory.get_short_term_context(conversation.id)
        risk_score, risk_signals = await self._risk_detector.assess(
            message, short_term_ctx
        )

        # ── Step 3a: Escalation path ───────────────────────────────────────
        if self._skill_router.get_triggered_skills(message, 0, risk_score) == [SKILL_ESCALATE]:
            return await self._handle_escalation(
                user=user,
                conversation_id=conversation.id,
                message=message,
                risk_score=risk_score,
                risk_signals=risk_signals,
            )

        # ── Step 3b: Normal response path ─────────────────────────────────
        long_term_ctx = await self._memory.get_long_term_context(message, user.id)
        llm_messages = self._assemble_prompt(short_term_ctx, long_term_ctx, message)

        response_text = await self._call_llm(llm_messages)

        # ── Step 4: Persist messages ───────────────────────────────────────
        await self._memory.save_message(
            conversation_id=conversation.id,
            role=MessageRole.USER,
            content=message,
            risk_score=risk_score,
        )

        # ── Step 5: Post-turn skills ───────────────────────────────────────
        message_count = await self._db.count_user_messages(user.id)
        skills_to_run = self._skill_router.get_triggered_skills(
            message, message_count, risk_score
        )

        triggered_skills: List[str] = []
        emotions: Optional[dict] = None

        if SKILL_ANALYZE_EMOTION in skills_to_run:
            emotions = await self._run_emotion_skill(user, conversation.id, short_term_ctx, message)
            if emotions:
                triggered_skills.append(SKILL_ANALYZE_EMOTION)

        if SKILL_ASTROLOGY in skills_to_run and user.birth_date:
            await self._run_astrology_skill(user, response_text)
            triggered_skills.append(SKILL_ASTROLOGY)

        # ── Step 6: Persist assistant message with skill metadata ──────────
        assistant_msg = await self._memory.save_message(
            conversation_id=conversation.id,
            role=MessageRole.ASSISTANT,
            content=response_text,
            triggered_skills=triggered_skills,
        )

        return ChatResponse(
            conversation_id=conversation.id,
            message=MessageResponse.model_validate(assistant_msg),
            escalated=False,
            emotions=emotions,
        )

    # ── Private helpers ────────────────────────────────────────────────────────

    async def _handle_escalation(
        self,
        user: User,
        conversation_id: uuid.UUID,
        message: str,
        risk_score: float,
        risk_signals: List[str],
    ) -> ChatResponse:
        escalation_result = await self._escalation_skill.execute(
            EscalationInput(
                user_id=user.id,
                conversation_id=conversation_id,
                message_content=message,
                risk_signals=risk_signals,
                risk_score=risk_score,
            )
        )

        # Persist both messages for counselor review
        await self._memory.save_message(
            conversation_id=conversation_id,
            role=MessageRole.USER,
            content=message,
            risk_score=risk_score,
            triggered_skills=[SKILL_ESCALATE],
        )
        assistant_msg = await self._memory.save_message(
            conversation_id=conversation_id,
            role=MessageRole.ASSISTANT,
            content=escalation_result.message,
            triggered_skills=[SKILL_ESCALATE],
        )

        return ChatResponse(
            conversation_id=conversation_id,
            message=MessageResponse.model_validate(assistant_msg),
            escalated=True,
            emotions=None,
        )

    def _assemble_prompt(
        self,
        short_term: List[dict],
        long_term: List[dict],
        current_message: str,
    ) -> List[dict]:
        """
        Build the message list for the LLM:
        [system prompt] + [long-term memory context] + [recent messages] + [current message]
        """
        return (
            [{"role": "system", "content": SYSTEM_PROMPT}]
            + long_term          # Injected as system messages
            + short_term         # Recent conversation history
            + [{"role": "user", "content": current_message}]
        )

    async def _call_llm(self, messages: List[dict]) -> str:
        response = await self._client.chat.completions.create(
            model=__import__("app.config", fromlist=["settings"]).settings.OPENAI_MODEL,
            messages=messages,
            temperature=0.7,
            max_tokens=1000,
        )
        return response.choices[0].message.content

    async def _run_emotion_skill(
        self,
        user: User,
        conversation_id: uuid.UUID,
        short_term_ctx: List[dict],
        current_message: str,
    ) -> Optional[dict]:
        try:
            result = await self._emotion_skill.execute(
                EmotionAnalysisInput(
                    user_id=user.id,
                    conversation_id=conversation_id,
                    messages=short_term_ctx + [{"role": "user", "content": current_message}],
                )
            )
            return result.emotion_scores
        except Exception as e:
            logger.error("emotion_skill_failed", error=str(e))
            return None

    async def _run_astrology_skill(self, user: User, response_text: str) -> None:
        """
        Astrology skill runs opportunistically when the user asks about their chart.
        Birth data must be set on the user profile.
        """
        try:
            if not all([user.birth_date, user.birth_lat, user.birth_lon, user.birth_city]):
                return
            await self._astrology_skill.execute(
                AstrologyInput(
                    birth_date=user.birth_date,
                    birth_city=user.birth_city,
                    birth_country=user.birth_country or "",
                    birth_lat=user.birth_lat,
                    birth_lon=user.birth_lon,
                )
            )
        except Exception as e:
            logger.error("astrology_skill_failed", error=str(e))
