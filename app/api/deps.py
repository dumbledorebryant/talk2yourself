import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.subscription import Subscription, SubscriptionStatus, SubscriptionTier
from app.models.user import User, UserRole

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/users/login")

# ── OpenAI client: singleton, shared across all requests ──────────────────────
# AsyncOpenAI manages its own connection pool internally.
_openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)


def get_openai_client() -> AsyncOpenAI:
    return _openai_client


# ── Auth dependencies ─────────────────────────────────────────────────────────

async def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    subject = decode_access_token(token)
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(subject)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token")

    user = await session.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or account disabled",
        )
    return user


async def get_premium_user(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    """
    Dependency for premium-only endpoints.
    Raises HTTP 402 if the user doesn't have an active premium subscription.
    """
    stmt = select(Subscription).where(Subscription.user_id == current_user.id)
    result = await session.execute(stmt)
    sub = result.scalar_one_or_none()

    is_premium = (
        sub is not None
        and sub.tier == SubscriptionTier.PREMIUM
        and sub.status in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING)
    )
    if not is_premium:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="An active Premium subscription is required for this feature.",
        )
    return current_user


async def require_counselor(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Dependency for counselor/admin-only endpoints."""
    if current_user.role not in (UserRole.COUNSELOR, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Counselor role required",
        )
    return current_user
