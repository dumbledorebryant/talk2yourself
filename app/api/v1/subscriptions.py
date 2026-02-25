from datetime import datetime, timezone
from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.config import settings
from app.models.subscription import Subscription, SubscriptionStatus, SubscriptionTier
from app.models.user import User
from app.schemas.subscription import (
    CheckoutSessionResponse,
    PortalSessionResponse,
    SubscriptionResponse,
)
from app.tools.payment import PaymentTool

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])
logger = structlog.get_logger()


@router.get("/", response_model=SubscriptionResponse)
async def get_subscription(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> SubscriptionResponse:
    """Return the current user's subscription status."""
    stmt = select(Subscription).where(Subscription.user_id == current_user.id)
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription record not found")
    return SubscriptionResponse.model_validate(sub)


@router.post("/checkout", response_model=CheckoutSessionResponse)
async def create_checkout_session(
    current_user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CheckoutSessionResponse:
    """
    Create a Stripe Checkout session for upgrading to Premium.
    Redirect the user to checkout_url in your frontend.
    """
    payment = PaymentTool()

    # Lazily create a Stripe customer on first checkout
    if not current_user.stripe_customer_id:
        customer_id = await payment.create_customer(current_user.email, current_user.full_name)
        current_user.stripe_customer_id = customer_id
        await session.flush()

    session_id, checkout_url = await payment.create_checkout_session(
        customer_id=current_user.stripe_customer_id,
        price_id=settings.STRIPE_PREMIUM_PRICE_ID,
        success_url="https://yourdomain.com/subscription/success?session_id={CHECKOUT_SESSION_ID}",
        cancel_url="https://yourdomain.com/subscription/cancel",
    )
    return CheckoutSessionResponse(checkout_url=checkout_url, session_id=session_id)


@router.post("/portal", response_model=PortalSessionResponse)
async def create_portal_session(
    current_user: Annotated[User, Depends(get_current_user)],
) -> PortalSessionResponse:
    """
    Create a Stripe billing portal URL.
    The user can manage/cancel their subscription without leaving your domain.
    """
    if not current_user.stripe_customer_id:
        raise HTTPException(
            status_code=400,
            detail="No Stripe customer record found. Complete a checkout first.",
        )
    payment = PaymentTool()
    portal_url = await payment.create_portal_session(
        customer_id=current_user.stripe_customer_id,
        return_url="https://yourdomain.com/account",
    )
    return PortalSessionResponse(portal_url=portal_url)


# ── Stripe Webhook ────────────────────────────────────────────────────────────
# Register this URL in Stripe Dashboard → Webhooks
# Events to subscribe: customer.subscription.created/updated/deleted

@router.post("/webhook", include_in_schema=False)
async def stripe_webhook(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
):
    """
    Stripe webhook endpoint for subscription lifecycle events.
    This is the single source of truth for subscription state changes.
    The DB is updated HERE — never optimistically in other endpoints.
    """
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    payment = PaymentTool()
    try:
        event = await payment.construct_webhook_event(payload, sig_header)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid webhook payload or signature")

    logger.info("stripe_webhook_received", event_type=event.type, event_id=event.id)

    handlers = {
        "customer.subscription.created": _on_subscription_created,
        "customer.subscription.updated": _on_subscription_updated,
        "customer.subscription.deleted": _on_subscription_deleted,
    }

    handler = handlers.get(event.type)
    if handler:
        await handler(event.data.object, session)

    return {"received": True}


async def _on_subscription_created(stripe_sub, session: AsyncSession) -> None:
    """Upgrade the matching user to premium."""
    user_stmt = select(User).where(User.stripe_customer_id == stripe_sub.customer)
    user = (await session.execute(user_stmt)).scalar_one_or_none()
    if not user:
        logger.warning("stripe_customer_not_found", customer_id=stripe_sub.customer)
        return

    sub_stmt = select(Subscription).where(Subscription.user_id == user.id)
    sub = (await session.execute(sub_stmt)).scalar_one_or_none()
    if not sub:
        return

    sub.tier = SubscriptionTier.PREMIUM
    sub.status = SubscriptionStatus.ACTIVE
    sub.stripe_subscription_id = stripe_sub.id
    sub.stripe_price_id = stripe_sub.items.data[0].price.id
    sub.current_period_start = datetime.fromtimestamp(
        stripe_sub.current_period_start, tz=timezone.utc
    )
    sub.current_period_end = datetime.fromtimestamp(
        stripe_sub.current_period_end, tz=timezone.utc
    )
    await session.flush()
    logger.info("subscription_upgraded_to_premium", user_id=str(user.id))


async def _on_subscription_updated(stripe_sub, session: AsyncSession) -> None:
    """Sync subscription status on any update (renewals, cancellation schedules)."""
    stmt = select(Subscription).where(
        Subscription.stripe_subscription_id == stripe_sub.id
    )
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if not sub:
        return

    # Map Stripe status string to our enum; default to ACTIVE if unknown
    try:
        sub.status = SubscriptionStatus(stripe_sub.status)
    except ValueError:
        sub.status = SubscriptionStatus.ACTIVE

    sub.cancel_at_period_end = stripe_sub.cancel_at_period_end
    sub.current_period_end = datetime.fromtimestamp(
        stripe_sub.current_period_end, tz=timezone.utc
    )
    await session.flush()


async def _on_subscription_deleted(stripe_sub, session: AsyncSession) -> None:
    """Downgrade to free tier when subscription is deleted/expired."""
    stmt = select(Subscription).where(
        Subscription.stripe_subscription_id == stripe_sub.id
    )
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if not sub:
        return

    sub.tier = SubscriptionTier.FREE
    sub.status = SubscriptionStatus.CANCELED
    sub.stripe_subscription_id = None
    sub.stripe_price_id = None
    await session.flush()
    logger.info("subscription_downgraded_to_free", subscription_id=str(sub.id))
