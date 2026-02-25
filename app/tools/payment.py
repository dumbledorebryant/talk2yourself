import structlog
import stripe

from app.config import settings
from app.tools.base import BaseTool

logger = structlog.get_logger()

stripe.api_key = settings.STRIPE_SECRET_KEY


class PaymentTool(BaseTool):
    """
    Stripe integration for subscription billing.

    All Stripe API calls are centralized here. The Subscription API uses
    this tool; business logic (e.g., upgrading the DB record) stays in the
    API handlers or skills — not here.

    Note: stripe-python is synchronous. For true async, wrap calls with
    asyncio.to_thread() in high-throughput scenarios.
    """

    name = "payment"
    description = "Stripe API integration for customer management and subscriptions"

    async def create_customer(self, email: str, name: str) -> str:
        """Create a Stripe Customer and return its ID."""
        customer = stripe.Customer.create(email=email, name=name)
        logger.info("stripe_customer_created", customer_id=customer.id, email=email)
        return customer.id

    async def create_checkout_session(
        self,
        customer_id: str,
        price_id: str,
        success_url: str,
        cancel_url: str,
    ) -> tuple[str, str]:
        """
        Create a hosted checkout session for upgrading to premium.
        Returns (session_id, checkout_url).
        """
        session = stripe.checkout.Session.create(
            customer=customer_id,
            mode="subscription",
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=success_url,
            cancel_url=cancel_url,
        )
        return session.id, session.url

    async def create_portal_session(self, customer_id: str, return_url: str) -> str:
        """Create a Stripe billing portal URL for self-serve subscription management."""
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=return_url,
        )
        return session.url

    async def construct_webhook_event(
        self, payload: bytes, sig_header: str
    ) -> stripe.Event:
        """
        Validate the Stripe-Signature header and parse the event payload.
        Raises ValueError on invalid signature — caller should return 400.
        """
        try:
            return stripe.Webhook.construct_event(
                payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
            )
        except stripe.error.SignatureVerificationError as e:
            logger.warning("stripe_invalid_webhook_sig", error=str(e))
            raise ValueError("Invalid webhook signature") from e

    async def cancel_subscription(self, subscription_id: str) -> None:
        """Schedule cancellation at the end of the current billing period."""
        stripe.Subscription.modify(subscription_id, cancel_at_period_end=True)
        logger.info("stripe_subscription_cancel_scheduled", subscription_id=subscription_id)
