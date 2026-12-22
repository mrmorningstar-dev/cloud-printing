"""The life of a print job: allowed state changes, settings checks and cleanup rules."""

import math
import re
import uuid
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .bus import WORKER, agent_channel, announce, user_channel
from .db import now
from .errors import ApiError
from .models import ACTIVE_STATES, Document, JobEvent, JobState, Printer, PrintJob

S = JobState

ALLOWED: dict[str, set[JobState]] = {
    S.awaiting_upload: {S.processing, S.cancelled, S.expired},
    S.processing: {S.queued, S.rejected, S.cancelled},
    S.queued: {S.claimed, S.cancelled, S.expired},
    # Nothing was printed yet, so a claimed job may safely go back to the queue.
    S.claimed: {S.printing, S.queued, S.failed, S.cancelled},
    # From here paper may have come out, so the job never returns to the queue by itself.
    # Only the PC can end it, also after the user asked to cancel.
    S.printing: {S.completed, S.failed, S.needs_attention, S.cancelled},
    # The PC lost its connection and reports the real result later.
    S.needs_attention: {S.completed, S.failed},
}


class PrintSettings(BaseModel):
    copies: int = Field(1, ge=1, le=99)
    color: bool = False
    duplex: Literal["none", "long_edge", "short_edge"] = "none"
    paper_size: str | None = Field(None, max_length=50, description="Empty: the printer's own")
    orientation: Literal["auto", "portrait", "landscape"] = "auto"
    page_range: str | None = Field(None, max_length=200, examples=["1-3,5"])
    # shrink: 100%, but smaller when the page would not fit inside the printer's margins.
    # fit: as large as those margins allow. actual: always 100%, so edges can be cut off.
    scale: Literal["shrink", "fit", "actual", "custom"] = "shrink"
    scale_percent: int = Field(100, ge=10, le=400, description="Used when scale is custom")
    pages_per_sheet: Literal[1, 2, 4, 6, 9, 16] = 1
    collate: bool = True
    quality: Literal["draft", "normal", "high"] = "normal"
    tray: str | None = Field(None, max_length=50, description="Empty: the printer chooses")

    @field_validator("page_range")
    @classmethod
    def check_range(cls, value: str | None) -> str | None:
        value = re.sub(r"\s", "", value or "") or None
        if value:
            parse_ranges(value)
        return value


class Capabilities(BaseModel):
    color: bool = False
    duplex: bool = False
    paper_sizes: list[str] = Field(default_factory=list, max_length=300)
    trays: list[str] = Field(default_factory=list, max_length=100)


def parse_ranges(text: str) -> list[tuple[int, int]]:
    ranges = []
    for part in text.split(","):
        match = re.fullmatch(r"([0-9]{1,6})(?:-([0-9]{1,6}))?", part)
        if not match:
            raise ValueError("Write pages like 1-3,5")
        first, last = int(match[1]), int(match[2] or match[1])
        if first < 1 or last < first:
            raise ValueError("Write pages like 1-3,5")
        ranges.append((first, last))
    return ranges


def count_pages(settings: PrintSettings, page_count: int) -> int:
    """Printed sides of paper. Raises ValueError when the range is outside the file."""
    selected = page_count
    if settings.page_range:
        ranges = parse_ranges(settings.page_range)
        if max(last for _, last in ranges) > page_count:
            raise ValueError(f"The file has only {page_count} pages.")
        selected = sum(last - first + 1 for first, last in ranges)
    return math.ceil(selected / settings.pages_per_sheet) * settings.copies


def check_supported(settings: PrintSettings, printer: Printer) -> None:
    can = Capabilities.model_validate(printer.capabilities)
    problem = None
    if settings.color and not can.color:
        problem = "This printer cannot print in colour."
    elif settings.duplex != "none" and not can.duplex:
        problem = "This printer cannot print on both sides."
    elif settings.paper_size and settings.paper_size not in can.paper_sizes:
        problem = f"This printer does not have the paper size {settings.paper_size}."
    elif settings.tray and settings.tray not in can.trays:
        problem = f"This printer does not have the tray {settings.tray}."
    if problem:
        raise ApiError(422, "not_supported_by_printer", problem)


async def lock_job(db: AsyncSession, job_id: uuid.UUID) -> PrintJob | None:
    return await db.scalar(
        select(PrintJob)
        .where(PrintJob.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def record(db: AsyncSession, job: PrintJob) -> None:
    db.add(JobEvent(job_id=job.id, state=job.state, message=job.message))
    announce(
        db,
        user_channel(job.user_id),
        "job.updated",
        job_id=str(job.id),
        state=job.state,
        message=job.message,
    )


async def move(db: AsyncSession, job: PrintJob, to: JobState, message: str = "") -> None:
    """Change the state of a job whose row is locked. The caller commits."""
    if to not in ALLOWED.get(job.state, set()):
        raise ApiError(409, "wrong_state", f"The job is already {job.state.replace('_', ' ')}.")
    job.state, job.message, job.updated_at = to, message[:300], now()
    if to is not S.claimed and to is not S.printing:
        job.lease_expires_at = None
    if to in (S.processing, S.queued):
        # A late report from an earlier claim must not count any more.
        job.claim_token_hash = None
    if to not in ACTIVE_STATES:
        job.finished_at = now()
    record(db, job)

    if to is S.processing:
        announce(db, WORKER, "wake")
    elif to is S.queued:
        agent_id = await db.scalar(select(Printer.agent_id).where(Printer.id == job.printer_id))
        announce(db, agent_channel(agent_id), "jobs.available")
    elif to in (S.completed, S.cancelled, S.rejected, S.expired):
        await release_document(db, job)


async def release_document(db: AsyncSession, job: PrintJob) -> None:
    """Ask the worker to delete the file now, unless another job still needs it.

    Failed and unclear jobs keep their file until its normal time limit, so that the
    user can retry without uploading again.
    """
    await db.flush()
    still_needed = (
        select(PrintJob.id)
        .where(
            PrintJob.document_id == job.document_id,
            PrintJob.id != job.id,
            PrintJob.state.in_([*ACTIVE_STATES, S.failed, S.needs_attention]),
        )
        .exists()
    )
    await db.execute(
        update(Document)
        .where(Document.id == job.document_id, Document.delete_by > now(), ~still_needed)
        .values(delete_by=now())
        .execution_options(synchronize_session=False)
    )
    announce(db, WORKER, "wake")


async def pages_today(db: AsyncSession, user_id: uuid.UUID, printer_id: uuid.UUID) -> int:
    """Pages this user printed, or has waiting, on this printer in the last 24 hours."""
    counted = [S.queued, S.claimed, S.printing, S.completed, S.needs_attention]
    return await db.scalar(
        select(func.coalesce(func.sum(PrintJob.pages), 0)).where(
            PrintJob.user_id == user_id,
            PrintJob.printer_id == printer_id,
            PrintJob.state.in_(counted),
            PrintJob.created_at > now() - timedelta(days=1),
        )
    )


def job_view(job: PrintJob, printer_name: str, document: Document) -> dict[str, Any]:
    can_retry = (
        job.state in (S.failed, S.needs_attention)
        and document.deleted_at is None
        and document.delete_by > now()
    )
    return {
        "id": job.id,
        "state": job.state,
        "message": job.message,
        "printer_id": job.printer_id,
        "printer_name": printer_name,
        "filename": document.filename,
        "page_count": document.page_count,
        "printed_pages": job.pages,
        "settings": job.settings,
        "can_cancel": S.cancelled in ALLOWED.get(job.state, set()) and not job.cancel_requested,
        "cancel_requested": job.cancel_requested,
        "can_retry": can_retry,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "expires_at": job.expires_at,
        "finished_at": job.finished_at,
    }
