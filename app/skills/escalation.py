import uuid
from datetime import datetime, timezone
from typing import List

import structlog
from pydantic import BaseModel

from app.skills.base import BaseSkill
from app.tools.database import DatabaseTool

logger = structlog.get_logger()


class EscalationInput(BaseModel):
    user_id: uuid.UUID
    conversation_id: uuid.UUID
    message_content: str
    risk_signals: List[str]
    risk_score: float


class EscalationOutput(BaseModel):
    escalated: bool
    escalation_id: str
    counselor_notified: bool
    # The message to display to the user — always contains crisis resources
    message: str


class EscalationSkill(BaseSkill[EscalationInput, EscalationOutput]):
    """
    Handles high-risk situations by:
    1. Logging the escalation event (structured log → alerting pipeline).
    2. Notifying the on-call counselor (webhook / email / PagerDuty).
    3. Returning a compassionate crisis-resource message to the user.

    Design priorities:
    - Reliability over speed: counselor notification failure is logged loudly
      but doesn't fail the user-facing response.
    - Audit trail: every escalation is logged with enough context for review.
    - No suppression: this skill should NEVER silently swallow errors.

    Plug in your own notification backend in `_notify_counselor()`.
    """

    name = "escalate_to_human"

    CRISIS_RESOURCES = """
If you're in immediate danger, please reach out now:
• National Suicide & Crisis Lifeline: call or text 988
• Crisis Text Line: text HOME to 741741
• Emergency Services: 911
"""

    def __init__(self, db: DatabaseTool):
        self._db = db

    async def execute(self, input: EscalationInput) -> EscalationOutput:
        escalation_id = str(uuid.uuid4())

        # Structured log — pipe this into your SIEM / alerting system
        logger.critical(
            "RISK_ESCALATION_TRIGGERED",
            escalation_id=escalation_id,
            user_id=str(input.user_id),
            conversation_id=str(input.conversation_id),
            risk_score=input.risk_score,
            risk_signals=input.risk_signals,
            message_snippet=input.message_content[:200],
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        # Notify counselor — non-blocking: failure is logged, not raised
        counselor_notified = False
        try:
            counselor_notified = await self._notify_counselor(
                escalation_id=escalation_id,
                user_id=input.user_id,
                risk_score=input.risk_score,
                risk_signals=input.risk_signals,
                message_snippet=input.message_content[:200],
            )
        except Exception as e:
            logger.error(
                "counselor_notification_failed",
                escalation_id=escalation_id,
                error=str(e),
            )

        user_message = (
            "I can hear that you're going through something really difficult right now, "
            "and I want you to know you're not alone in this.\n\n"
            "I've flagged this conversation for one of our counselors, who will reach out to you soon.\n"
            f"{self.CRISIS_RESOURCES}\n"
            "I'm still here with you. Would you like to keep talking?"
        )

        return EscalationOutput(
            escalated=True,
            escalation_id=escalation_id,
            counselor_notified=counselor_notified,
            message=user_message,
        )

    async def _notify_counselor(
        self,
        escalation_id: str,
        user_id: uuid.UUID,
        risk_score: float,
        risk_signals: List[str],
        message_snippet: str,
    ) -> bool:
        """
        Send an alert to the on-call counselor.

        Replace this stub with your actual notification mechanism:
        - AWS SES email
        - PagerDuty incident
        - Slack webhook
        - Internal escalation queue

        Returns True if notification was sent successfully.
        """
        from app.config import settings

        payload = {
            "escalation_id": escalation_id,
            "user_id": str(user_id),
            "risk_score": risk_score,
            "risk_signals": risk_signals,
            "message_snippet": message_snippet,
            "alert_email": settings.ESCALATION_ALERT_EMAIL,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        # TODO: replace with real notification
        logger.info("counselor_alert_payload", **payload)
        return True  # Assume success for now
