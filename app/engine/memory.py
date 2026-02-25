import uuid
from typing import List, Optional

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation, Message, MessageRole
from app.tools.vector_store import VectorStoreTool

logger = structlog.get_logger()

# Number of recent messages always included in the LLM context window
SHORT_TERM_WINDOW = 20

# Number of semantically-similar past messages injected as long-term context
LONG_TERM_RETRIEVAL_LIMIT = 5


class ChatMemory:
    """
    Manages two memory tiers for the chat engine:

    Short-term memory
        The last SHORT_TERM_WINDOW messages from the current conversation.
        Always injected into the LLM prompt in chronological order.
        Provides immediate conversational continuity.

    Long-term memory
        Messages from ANY past conversation that are semantically similar
        to the user's current message, retrieved via pgvector cosine search.
        Injected as a system-level context block.
        Enables the AI to "remember" relevant past disclosures without
        needing to load entire conversation histories into the context window.

    Design: ChatMemory is stateless between requests. All persistence goes
    through the DB session; nothing is stored in instance variables.
    """

    def __init__(self, session: AsyncSession, vector_store: VectorStoreTool):
        self._session = session
        self._vector_store = vector_store

    async def get_or_create_conversation(
        self, user_id: uuid.UUID, conversation_id: Optional[uuid.UUID] = None
    ) -> Conversation:
        """
        Return an existing active conversation, or create a new one.
        If conversation_id is provided but not found/owned by user, creates fresh.
        """
        if conversation_id:
            stmt = select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
                Conversation.is_active == True,
            )
            result = await self._session.execute(stmt)
            conv = result.scalar_one_or_none()
            if conv:
                return conv

        conv = Conversation(user_id=user_id)
        self._session.add(conv)
        await self._session.flush()
        logger.info("conversation_created", conversation_id=str(conv.id), user_id=str(user_id))
        return conv

    async def get_short_term_context(self, conversation_id: uuid.UUID) -> List[dict]:
        """
        Return the last SHORT_TERM_WINDOW messages formatted for LLM input.
        Fetches DESC to get the most recent, then reverses for chronological order.
        """
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(SHORT_TERM_WINDOW)
        )
        result = await self._session.execute(stmt)
        messages = list(reversed(result.scalars().all()))
        return [{"role": m.role.value, "content": m.content} for m in messages]

    async def get_long_term_context(
        self, query: str, user_id: uuid.UUID
    ) -> List[dict]:
        """
        Retrieve semantically similar past messages and format as a system message.
        Returns empty list if no relevant memories found above similarity threshold.
        """
        similar = await self._vector_store.search_similar_messages(
            query=query,
            user_id=user_id,
            limit=LONG_TERM_RETRIEVAL_LIMIT,
        )
        if not similar:
            return []

        memory_lines = "\n".join(
            f"- [{r['role']}] ({round(r['similarity'] * 100)}% match): {r['content'][:150]}"
            for r in similar
        )
        return [
            {
                "role": "system",
                "content": (
                    "The following are relevant excerpts from the user's past conversations "
                    "that may provide helpful context:\n" + memory_lines
                ),
            }
        ]

    async def save_message(
        self,
        conversation_id: uuid.UUID,
        role: MessageRole,
        content: str,
        emotion_label: Optional[str] = None,
        risk_score: Optional[float] = None,
        triggered_skills: Optional[List[str]] = None,
    ) -> Message:
        """
        Persist a message to the DB and store its embedding for future retrieval.
        The embedding is stored inline so we don't need a separate indexing job.
        """
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            emotion_label=emotion_label,
            risk_score=risk_score,
            triggered_skills=triggered_skills or [],
        )
        self._session.add(msg)
        await self._session.flush()

        # Generate and store the embedding (async, but within the same request)
        await self._vector_store.store_message_embedding(msg.id, content)

        return msg
