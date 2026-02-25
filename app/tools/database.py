import uuid
from datetime import datetime
from typing import Any, Generic, List, Optional, Type, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base
from app.tools.base import BaseTool

T = TypeVar("T", bound=Base)


class DatabaseTool(BaseTool):
    """
    Thin async wrapper around the SQLAlchemy session.

    Provides common CRUD patterns so Skills don't need to know SQLAlchemy
    internals. Complex queries that don't fit generic helpers can access
    the raw session via `.session`.

    Design: DatabaseTool is request-scoped — instantiated per-request with
    the session from the FastAPI `get_db` dependency.
    """

    name = "database"
    description = "Structured access to PostgreSQL via SQLAlchemy async session"

    def __init__(self, session: AsyncSession):
        self._session = session

    # ── Generic CRUD ──────────────────────────────────────────────────────────

    async def get_by_id(self, model: Type[T], id: uuid.UUID) -> Optional[T]:
        return await self._session.get(model, id)

    async def get_by_field(self, model: Type[T], field: str, value: Any) -> Optional[T]:
        stmt = select(model).where(getattr(model, field) == value)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_field(
        self, model: Type[T], field: str, value: Any, limit: int = 100
    ) -> List[T]:
        stmt = select(model).where(getattr(model, field) == value).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, instance: T) -> T:
        self._session.add(instance)
        # flush = send SQL to DB within this transaction without committing.
        # This populates DB-generated fields (id, created_at) on the instance.
        await self._session.flush()
        await self._session.refresh(instance)
        return instance

    async def update(self, instance: T) -> T:
        await self._session.flush()
        await self._session.refresh(instance)
        return instance

    async def delete(self, instance: T) -> None:
        await self._session.delete(instance)
        await self._session.flush()

    # ── Domain-specific queries ───────────────────────────────────────────────

    async def get_messages_in_date_range(
        self, user_id: uuid.UUID, start: datetime, end: datetime
    ) -> List:
        """Used by ReportGeneratorSkill to fetch 30-day conversation history."""
        from app.models.conversation import Conversation, Message

        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(
                Conversation.user_id == user_id,
                Message.created_at >= start,
                Message.created_at <= end,
            )
            .order_by(Message.created_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def count_user_messages(self, user_id: uuid.UUID) -> int:
        """Used by SkillRouter to decide whether to run emotion analysis."""
        from app.models.conversation import Conversation, Message

        stmt = (
            select(func.count(Message.id))
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.user_id == user_id)
        )
        result = await self._session.execute(stmt)
        return result.scalar() or 0

    @property
    def session(self) -> AsyncSession:
        """
        Escape hatch for complex queries not covered by the helpers above.
        Use sparingly — keep query logic in the tool, not in skills.
        """
        return self._session
