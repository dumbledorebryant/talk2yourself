import uuid
from typing import List

import structlog
from openai import AsyncOpenAI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.tools.base import BaseTool

logger = structlog.get_logger()


class VectorStoreTool(BaseTool):
    """
    Semantic similarity search over message embeddings stored in pgvector.

    Used by ChatMemory to implement long-term memory: given the user's
    current message, find semantically relevant past messages from previous
    conversations and inject them as context.

    Why pgvector instead of a dedicated vector DB?
    - Avoids an extra infrastructure dependency.
    - Message embeddings are naturally co-located with message data.
    - pgvector's performance is sufficient for per-user recall at this scale.
    """

    name = "vector_store"
    description = "Semantic similarity search over conversation embeddings using pgvector"

    def __init__(self, session: AsyncSession, openai_client: AsyncOpenAI):
        self._session = session
        self._client = openai_client

    async def embed(self, text: str) -> List[float]:
        """Generate a float vector for text using the configured embedding model."""
        response = await self._client.embeddings.create(
            model=settings.OPENAI_EMBEDDING_MODEL,
            input=text,
            dimensions=settings.OPENAI_EMBEDDING_DIMENSIONS,
        )
        return response.data[0].embedding

    async def store_message_embedding(self, message_id: uuid.UUID, content: str) -> None:
        """Compute and persist the embedding for a saved message."""
        from app.models.conversation import Message

        vector = await self.embed(content)
        msg = await self._session.get(Message, message_id)
        if msg:
            msg.embedding = vector
            await self._session.flush()

    async def search_similar_messages(
        self,
        query: str,
        user_id: uuid.UUID,
        limit: int = 5,
        similarity_threshold: float = 0.75,
    ) -> List[dict]:
        """
        Find past messages semantically similar to `query` for the given user.

        Uses pgvector's cosine distance operator (<=>).
        cosine_similarity = 1 - cosine_distance
        We filter messages where similarity > threshold to avoid noisy results.

        Returns messages sorted by similarity descending.
        """
        query_vector = await self.embed(query)

        stmt = text("""
            SELECT
                m.id,
                m.content,
                m.role,
                m.created_at,
                1 - (m.embedding <=> :query_vector::vector) AS similarity
            FROM messages m
            JOIN conversations c ON m.conversation_id = c.id
            WHERE
                c.user_id = :user_id
                AND m.embedding IS NOT NULL
                AND 1 - (m.embedding <=> :query_vector::vector) > :threshold
            ORDER BY similarity DESC
            LIMIT :limit
        """)

        result = await self._session.execute(
            stmt,
            {
                "query_vector": str(query_vector),
                "user_id": str(user_id),
                "threshold": similarity_threshold,
                "limit": limit,
            },
        )
        rows = result.fetchall()
        logger.debug("vector_search_results", count=len(rows), user_id=str(user_id))
        return [
            {
                "id": str(r.id),
                "content": r.content,
                "role": r.role,
                "similarity": round(r.similarity, 3),
            }
            for r in rows
        ]
