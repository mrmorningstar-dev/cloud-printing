import hashlib
import json
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from .. import storage
from ..bus import agent_channel, announce, commit
from ..config import get_settings
from ..db import Db, now
from ..deps import CurrentUser, UserPrinter, get_printer
from ..errors import ApiError, not_found
from ..jobs import PrintSettings, check_supported, job_view, lock_job, move, record
from ..models import ACTIVE_STATES, Document, JobEvent, JobState, Printer, PrintJob, User

router = APIRouter(prefix="/jobs", tags=["print jobs"])

IdempotencyKey = Annotated[str, Header(min_length=8, max_length=80)]


class NewJob(BaseModel):
    printer_id: uuid.UUID
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(ge=1)
    settings: PrintSettings = PrintSettings()


def request_hash(data: object) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


async def earlier_job(
    db: AsyncSession, user_id: uuid.UUID, key: str, body_hash: str
) -> PrintJob | None:
    """The job an earlier request with this key made, so that a double tap prints once."""
    job = await db.scalar(
        select(PrintJob)
        .where(PrintJob.user_id == user_id, PrintJob.idempotency_key == key)
        .options(joinedload(PrintJob.document), joinedload(PrintJob.printer))
    )
    if job and job.request_hash != body_hash:
        raise ApiError(409, "key_reused", "This Idempotency-Key was used for a different job.")
    return job


async def check_can_add(db: AsyncSession, user: User, up: UserPrinter) -> None:
    if not up.printer.enabled or not up.printer.available:
        raise ApiError(409, "printer_off", "This printer is not accepting jobs.")
    active = await db.scalar(
        select(func.count())
        .select_from(PrintJob)
        .where(PrintJob.user_id == user.id, PrintJob.state.in_(ACTIVE_STATES))
    )
    if active >= get_settings().max_active_jobs_per_user:
        raise ApiError(429, "too_many_jobs", "Too many jobs are waiting. Please try again later.")


def created_view(job: PrintJob, printer_name: str, document: Document) -> dict:
    view = {"job": job_view(job, printer_name, document), "upload": None}
    if job.state == JobState.awaiting_upload:
        view["upload"] = storage.upload_link(
            document.upload_key, document.content_type, document.size_bytes
        )
    return view


@router.post("", status_code=201)
async def create_job(
    body: NewJob, idempotency_key: IdempotencyKey, user: CurrentUser, db: Db, response: Response
) -> dict:
    """Create a job and get a link to upload the file to. Then call `/jobs/{id}/uploaded`."""
    s, key = get_settings(), f"job:{idempotency_key}"
    body_hash = request_hash(body.model_dump())
    if job := await earlier_job(db, user.id, key, body_hash):
        response.status_code = 200
        return created_view(job, job.printer.display_name, job.document)

    up = await get_printer(db, user, body.printer_id)
    await check_can_add(db, user, up)
    check_supported(body.settings, up.printer)
    if body.size_bytes > s.max_upload_bytes:
        raise ApiError(413, "file_too_large", f"The largest file size is {s.max_upload_mb} MB.")

    delete_by = now() + timedelta(hours=s.keep_files_hours)
    document = Document(
        owner_id=user.id,
        filename=body.filename,
        content_type=body.content_type,
        size_bytes=body.size_bytes,
        delete_by=delete_by,
    )
    db.add(document)
    await db.flush()
    job = PrintJob(
        user_id=user.id,
        printer_id=up.printer.id,
        document_id=document.id,
        idempotency_key=key,
        request_hash=body_hash,
        settings=body.settings.model_dump(),
        state=JobState.awaiting_upload,
        expires_at=delete_by,
    )
    db.add(job)
    return await save_new(db, job, up.printer.display_name, document, response)


async def save_new(
    db: AsyncSession,
    job: PrintJob,
    printer_name: str,
    document: Document,
    response: Response,
) -> dict:
    user_id, key, body_hash = job.user_id, job.idempotency_key, job.request_hash
    try:
        await db.flush()
    except IntegrityError:
        # The same request arrived twice at the same moment, and the other one won.
        await db.rollback()
        job = await earlier_job(db, user_id, key, body_hash)
        response.status_code = 200
        return created_view(job, job.printer.display_name, job.document)
    record(db, job)
    if document.page_count is not None:  # a retry: the file is already here and checked
        await move(db, job, JobState.processing)
    await commit(db)
    return created_view(job, printer_name, document)


async def own_job(db: AsyncSession, user: User, job_id: uuid.UUID, lock: bool = False) -> PrintJob:
    if lock:
        await lock_job(db, job_id)
    job = await db.scalar(
        select(PrintJob)
        .where(PrintJob.id == job_id, PrintJob.user_id == user.id)
        .options(joinedload(PrintJob.document), joinedload(PrintJob.printer))
    )
    if not job:
        raise not_found("Job")
    return job


@router.post("/{job_id}/uploaded")
async def upload_finished(job_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    job = await own_job(db, user, job_id)
    if job.state == JobState.awaiting_upload:
        size = await storage.size_of(job.document.upload_key)
        if size is None:
            raise ApiError(409, "not_uploaded", "The file has not arrived yet.")
        if size > get_settings().max_upload_bytes:
            raise ApiError(413, "file_too_large", "The file is too large.")
        job = await own_job(db, user, job_id, lock=True)
        if job.state == JobState.awaiting_upload:
            job.document.size_bytes = size
            await move(db, job, JobState.processing)
            await commit(db)
    return job_view(job, job.printer.display_name, job.document)


@router.get("")
async def list_jobs(
    user: CurrentUser,
    db: Db,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    """My jobs, newest first. Pass `next_before` back as `before` to get the next page."""
    query = (
        select(PrintJob)
        .where(PrintJob.user_id == user.id)
        .options(joinedload(PrintJob.document), joinedload(PrintJob.printer))
        .order_by(PrintJob.created_at.desc())
        .limit(limit)
    )
    if before:
        query = query.where(PrintJob.created_at < before)
    jobs = (await db.scalars(query)).all()
    return {
        "jobs": [job_view(j, j.printer.display_name, j.document) for j in jobs],
        "next_before": jobs[-1].created_at if len(jobs) == limit else None,
    }


@router.get("/{job_id}")
async def show_job(job_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    job = await own_job(db, user, job_id)
    events = await db.scalars(
        select(JobEvent).where(JobEvent.job_id == job.id).order_by(JobEvent.id)
    )
    return job_view(job, job.printer.display_name, job.document) | {
        "events": [
            {"state": e.state, "message": e.message, "created_at": e.created_at} for e in events
        ]
    }


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    job = await own_job(db, user, job_id, lock=True)
    if job.state == JobState.printing:
        # The document is at the PC, for example waiting for paper. The PC stops it.
        if not job.cancel_requested:
            job.cancel_requested = True
            agent_id = await db.scalar(select(Printer.agent_id).where(Printer.id == job.printer_id))
            announce(db, agent_channel(agent_id), "job.cancel", job_id=str(job.id))
            await commit(db)
    elif job.state != JobState.cancelled:
        await move(db, job, JobState.cancelled, "Cancelled by you.")
        await commit(db)
    return job_view(job, job.printer.display_name, job.document)


@router.post("/{job_id}/retry", status_code=201)
async def retry_job(
    job_id: uuid.UUID,
    idempotency_key: IdempotencyKey,
    user: CurrentUser,
    db: Db,
    response: Response,
) -> dict:
    """Print the same file again as a new job, without uploading it again."""
    key, body_hash = f"retry:{idempotency_key}", request_hash(["retry", job_id])
    if again := await earlier_job(db, user.id, key, body_hash):
        response.status_code = 200
        return created_view(again, again.printer.display_name, again.document)
    old = await own_job(db, user, job_id)
    if old.state not in (JobState.failed, JobState.needs_attention):
        raise ApiError(409, "wrong_state", "Only a job that did not finish can be retried.")
    document = await db.get_one(Document, old.document_id, with_for_update=True)
    if document.deleted_at or document.delete_by <= now():
        raise ApiError(410, "file_deleted", "The file was deleted. Please upload it again.")
    up = await get_printer(db, user, old.printer_id)
    await check_can_add(db, user, up)
    job = PrintJob(
        user_id=user.id,
        printer_id=old.printer_id,
        document_id=document.id,
        idempotency_key=key,
        request_hash=body_hash,
        settings=old.settings,
        state=JobState.awaiting_upload,
        expires_at=document.delete_by,
    )
    db.add(job)
    return await save_new(db, job, up.printer.display_name, document, response)
