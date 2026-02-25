from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException
from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, get_openai_client
from app.engine.chat_engine import ChatEngine
from app.models.conversation import Conversation
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse, ConversationSummary

router = APIRouter(prefix="/chat", tags=["chat"])
logger = structlog.get_logger()


@router.post("/", response_model=ChatResponse)
async def send_message(
    request: ChatRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
    openai_client: Annotated[AsyncOpenAI, Depends(get_openai_client)],
) -> ChatResponse:
    """
    Send a message and receive an AI wellness companion response.

    - Omit `conversation_id` to start a new conversation.
    - Pass an existing `conversation_id` to continue a session.
    - Risk detection runs on every message. High-risk messages trigger
      automatic escalation to a human counselor.
    - Emotion analysis runs every 5 messages to track emotional trends.

    Returns the assistant's message plus optional emotion data and an
    `escalated` flag indicating whether a counselor has been notified.
    """
    engine = ChatEngine(session, openai_client)
    try:
        return await engine.chat(
            user=current_user,
            message=request.message,
            conversation_id=request.conversation_id,
        )
    except Exception as e:
        logger.error(
            "chat_engine_error",
            user_id=str(current_user.id),
            error=str(e),
        )
        raise HTTPException(status_code=500, detail="Chat engine encountered an error")


@router.get("/conversations", response_model=list[ConversationSummary])
async def list_conversations(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[ConversationSummary]:
    """List all active conversations for the current user, newest first."""
    stmt = (
        select(Conversation)
        .where(
            Conversation.user_id == current_user.id,
            Conversation.is_active == True,
        )
        .order_by(Conversation.created_at.desc())
    )
    result = await session.execute(stmt)
    conversations = result.scalars().all()
    return [ConversationSummary.model_validate(c) for c in conversations]


@router.delete("/conversations/{conversation_id}", status_code=204)
async def archive_conversation(
    conversation_id: str,
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """
    Soft-delete a conversation by setting is_active=False.
    Messages are retained for report generation and audit purposes.
    """
    import uuid

    stmt = select(Conversation).where(
        Conversation.id == uuid.UUID(conversation_id),
        Conversation.user_id == current_user.id,
    )
    result = await session.execute(stmt)
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conv.is_active = False
    await session.flush()
