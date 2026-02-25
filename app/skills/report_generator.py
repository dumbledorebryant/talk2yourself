import uuid
from datetime import date, datetime, timezone
from io import BytesIO

import structlog
from openai import AsyncOpenAI
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

from app.models.report import Report, ReportStatus
from app.skills.base import BaseSkill
from app.tools.database import DatabaseTool
from app.tools.file_storage import FileStorageTool

logger = structlog.get_logger()


class ReportGenerateInput(BaseModel):
    user_id: uuid.UUID
    report_id: uuid.UUID
    period_start: date
    period_end: date


class ReportGenerateOutput(BaseModel):
    report_id: uuid.UUID
    pdf_url: str
    summary: str  # First 300 chars of the report for API response


class ReportGeneratorSkill(BaseSkill[ReportGenerateInput, ReportGenerateOutput]):
    """
    Monthly emotional wellness report pipeline:

    1. Query all messages for the 30-day period from DB.
    2. LLM synthesizes a structured narrative report from the conversation history.
    3. ReportLab renders the narrative into a PDF.
    4. PDF is uploaded to S3; a 7-day pre-signed URL is returned.
    5. Report record is updated to COMPLETED with the URL.

    Designed to run as a FastAPI BackgroundTask — the API returns 202 immediately
    and the client polls GET /reports/{id} until status=completed.

    Premium feature: callers must verify subscription before invoking.
    """

    name = "generate_report"

    def __init__(self, db: DatabaseTool, storage: FileStorageTool, openai_client: AsyncOpenAI):
        self._db = db
        self._storage = storage
        self._client = openai_client

    async def execute(self, input: ReportGenerateInput) -> ReportGenerateOutput:
        report = await self._db.get_by_id(Report, input.report_id)
        if not report:
            raise ValueError(f"Report {input.report_id} not found")

        report.status = ReportStatus.GENERATING
        await self._db.update(report)

        try:
            # ── Step 1: Fetch messages ────────────────────────────────────────
            start_dt = datetime.combine(
                input.period_start, datetime.min.time()
            ).replace(tzinfo=timezone.utc)
            end_dt = datetime.combine(
                input.period_end, datetime.max.time()
            ).replace(tzinfo=timezone.utc)

            messages = await self._db.get_messages_in_date_range(
                input.user_id, start_dt, end_dt
            )

            # ── Step 2: LLM narrative synthesis ──────────────────────────────
            if messages:
                report_text = await self._generate_report_text(
                    messages, input.period_start, input.period_end
                )
            else:
                report_text = (
                    "No conversation data was found for this period. "
                    "Start chatting and check back next month for your first wellness report!"
                )

            # ── Step 3: Render PDF ────────────────────────────────────────────
            pdf_bytes = self._render_pdf(report_text, input.period_start, input.period_end)

            # ── Step 4: Upload to S3 ──────────────────────────────────────────
            key = FileStorageTool.build_report_key(input.user_id, input.report_id)
            await self._storage.upload_file(pdf_bytes, key)
            pdf_url = await self._storage.generate_presigned_url(
                key, expires_in=86400 * 7  # 7-day URL
            )

            # ── Step 5: Update record ─────────────────────────────────────────
            report.status = ReportStatus.COMPLETED
            report.report_text = report_text
            report.pdf_url = pdf_url
            report.completed_at = datetime.now(timezone.utc)
            await self._db.update(report)

            logger.info(
                "report_generated",
                report_id=str(input.report_id),
                user_id=str(input.user_id),
                message_count=len(messages),
            )

            summary = report_text[:300] + "…" if len(report_text) > 300 else report_text
            return ReportGenerateOutput(
                report_id=input.report_id, pdf_url=pdf_url, summary=summary
            )

        except Exception as e:
            report.status = ReportStatus.FAILED
            report.error_message = str(e)
            await self._db.update(report)
            logger.error("report_generation_failed", report_id=str(input.report_id), error=str(e))
            raise

    async def _generate_report_text(
        self, messages: list, period_start: date, period_end: date
    ) -> str:
        """Synthesize a structured wellness report from raw conversation messages."""
        # Sample up to 100 messages; trim content to manage token count
        sample = messages[-100:]
        conversation_text = "\n".join(
            f"[{m.created_at.strftime('%b %d')}] {m.role.upper()}: {m.content[:200]}"
            for m in sample
        )

        prompt = f"""You are a compassionate mental wellness analyst.
Review this conversation history from {period_start} to {period_end} and write a Monthly Wellness Report.

Structure the report with these sections (use ** for section headers):
**Emotional Overview** — dominant emotions and overall emotional arc
**Key Themes** — recurring topics, concerns, or areas of growth
**Progress Highlights** — positive moments, breakthroughs, or resilience shown
**Areas for Attention** — patterns that may benefit from extra care
**Self-Care Recommendations** — 3–5 specific, actionable suggestions

Tone: warm, strengths-based, non-clinical. Never diagnose. Always encourage.
Write in flowing paragraphs, not bullet points.

Conversation history (sample):
{conversation_text}"""

        response = await self._client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.6,
            max_tokens=2000,
        )
        return response.choices[0].message.content

    def _render_pdf(self, report_text: str, period_start: date, period_end: date) -> bytes:
        """Convert the report narrative into a formatted PDF using ReportLab."""
        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=letter,
            rightMargin=inch,
            leftMargin=inch,
            topMargin=inch,
            bottomMargin=inch,
        )

        styles = getSampleStyleSheet()
        BRAND_PURPLE = colors.HexColor("#5C4DB1")
        GRAY = colors.HexColor("#555555")

        title_style = ParagraphStyle(
            "Title", parent=styles["Heading1"],
            fontSize=22, textColor=BRAND_PURPLE, spaceAfter=6,
        )
        subtitle_style = ParagraphStyle(
            "Subtitle", parent=styles["Normal"],
            fontSize=11, textColor=GRAY, spaceAfter=20,
        )
        section_style = ParagraphStyle(
            "Section", parent=styles["Normal"],
            fontSize=13, textColor=BRAND_PURPLE,
            spaceBefore=12, spaceAfter=4, fontName="Helvetica-Bold",
        )
        body_style = ParagraphStyle(
            "Body", parent=styles["Normal"],
            fontSize=11, leading=17, spaceAfter=8, textColor=GRAY,
        )

        story = [
            Paragraph("Monthly Wellness Report", title_style),
            Paragraph(
                f"{period_start.strftime('%B %d, %Y')} — {period_end.strftime('%B %d, %Y')}",
                subtitle_style,
            ),
            HRFlowable(width="100%", thickness=1, color=BRAND_PURPLE, spaceAfter=16),
        ]

        for line in report_text.split("\n"):
            stripped = line.strip()
            if not stripped:
                story.append(Spacer(1, 6))
            elif stripped.startswith("**") and stripped.endswith("**"):
                header = stripped.strip("*").strip()
                story.append(Paragraph(header, section_style))
            else:
                story.append(Paragraph(stripped, body_style))

        doc.build(story)
        return buffer.getvalue()


# avoid circular import
from app.config import settings  # noqa: E402
