import uuid
from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel

from app.models.report import ReportStatus


class ReportGenerateRequest(BaseModel):
    # Defaults to the last 30 days if omitted
    period_start: Optional[date] = None
    period_end: Optional[date] = None


class ReportResponse(BaseModel):
    id: uuid.UUID
    period_start: date
    period_end: date
    status: ReportStatus
    pdf_url: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = {"from_attributes": True}
