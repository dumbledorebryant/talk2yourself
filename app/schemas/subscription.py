import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from app.models.subscription import SubscriptionStatus, SubscriptionTier


class SubscriptionResponse(BaseModel):
    id: uuid.UUID
    tier: SubscriptionTier
    status: SubscriptionStatus
    current_period_end: Optional[datetime] = None
    cancel_at_period_end: bool

    model_config = {"from_attributes": True}


class CheckoutSessionResponse(BaseModel):
    checkout_url: str
    session_id: str


class PortalSessionResponse(BaseModel):
    portal_url: str
