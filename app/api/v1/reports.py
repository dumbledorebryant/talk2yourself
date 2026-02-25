import uuid
from datetime import date, timedelta
from typing import Annotated

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_openai_client, get_premium_user
from app.models.report import Report
from app.models.user import User
from app.schemas.report import ReportGenerateRequest, ReportResponse
from app.skills.report_generator import ReportGenerateInput, ReportGeneratorSkill
from app.tools.database import DatabaseTool
from app.tools.file_storage import FileStorageTool

router = APIRouter(prefix="/reports", tags=["reports"])
logger = structlog.get_logger()


async def _generate_report_background(
    report_id: uuid.UUID,
    user_id: uuid.UUID,
    period_start: date,
    period_end: date,
    session: AsyncSession,
    openai_client: AsyncOpenAI,
) -> None:
    """
    Background task that runs the ReportGeneratorSkill.
    Errors are caught and written to the report record by the skill itself.
    """
    db = DatabaseTool(session)
    storage = FileStorageTool()
    skill = ReportGeneratorSkill(db, storage, openai_client)
    try:
        await skill.execute(
            ReportGenerateInput(
                user_id=user_id,
                report_id=report_id,
                period_start=period_start,
                period_end=period_end,
            )
        )
    except Exception as e:
        logger.error("background_report_failed", report_id=str(report_id), error=str(e))


@router.post("/generate", response_model=ReportResponse, status_code=202)
async def generate_report(
    request: ReportGenerateRequest,
    background_tasks: BackgroundTasks,
    current_user: Annotated[User, Depends(get_premium_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
    openai_client: Annotated[AsyncOpenAI, Depends(get_openai_client)],
) -> ReportResponse:
    """
    Trigger monthly wellness report generation (premium only).

    Returns HTTP 202 immediately with a PENDING report record.
    Poll GET /reports/{id} until status becomes 'completed'.

    Default period: last 30 days. Pass custom dates to override.
    """
    period_end = request.period_end or date.today()
    period_start = request.period_start or (period_end - timedelta(days=30))

    # Create the report record synchronously so the client has an ID to poll
    report = Report(
        user_id=current_user.id,
        period_start=period_start,
        period_end=period_end,
    )
    session.add(report)
    await session.flush()
    await session.refresh(report)

    # Kick off generation asynchronously
    background_tasks.add_task(
        _generate_report_background,
        report_id=report.id,
        user_id=current_user.id,
        period_start=period_start,
        period_end=period_end,
        session=session,
        openai_client=openai_client,
    )

    logger.info(
        "report_generation_queued",
        report_id=str(report.id),
        user_id=str(current_user.id),
        period=f"{period_start}–{period_end}",
    )
    return ReportResponse.model_validate(report)


@router.get("/", response_model=list[ReportResponse])
async def list_reports(
    current_user: Annotated[User, Depends(get_premium_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[ReportResponse]:
    """List all reports for the current user, newest first."""
    stmt = (
        select(Report)
        .where(Report.user_id == current_user.id)
        .order_by(Report.created_at.desc())
    )
    result = await session.execute(stmt)
    return [ReportResponse.model_validate(r) for r in result.scalars().all()]


@router.get("/{report_id}", response_model=ReportResponse)
async def get_report(
    report_id: uuid.UUID,
    current_user: Annotated[User, Depends(get_premium_user)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> ReportResponse:
    """
    Get report status and PDF URL.
    When status='completed', pdf_url is a 7-day pre-signed S3 URL.
    """
    stmt = select(Report).where(
        Report.id == report_id,
        Report.user_id == current_user.id,
    )
    result = await session.execute(stmt)
    report = result.scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return ReportResponse.model_validate(report)
