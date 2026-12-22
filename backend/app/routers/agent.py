"""What the program on the printer PC calls."""

import hmac
import uuid
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import or_, select
from sqlalchemy.orm import joinedload

from .. import storage
from ..bus import commit
from ..config import get_settings
from ..db import Db, now
from ..deps import CurrentAgent
from ..errors import ApiError, not_found
from ..jobs import Capabilities, lock_job, move, record
from ..models import Agent, JobState, Printer, PrinterAccess, PrintJob, User
from ..security import new_token, token_hash

router = APIRouter(prefix="/agent", tags=["print agent"])


class AgentPrinter(BaseModel):
    local_name: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    capabilities: Capabilities = Capabilities()
    status: Literal["ready", "offline", "error"] = "ready"
    status_message: str = Field("", max_length=300)


class PrinterList(BaseModel):
    version: str = Field("", max_length=40)
    printers: list[AgentPrinter] = Field(max_length=200)


class StatusReport(BaseModel):
    claim_token: str = Field(max_length=100)
    # claimed / printing: still working, keep the job reserved.
    # queued: give the job back; allowed only before printing starts.
    # cancelled: removed from the Windows queue, because the user asked for it.
    state: Literal[
        "claimed", "printing", "queued", "completed", "failed", "needs_attention", "cancelled"
    ]
    message: str = Field("", max_length=300)


@router.put("/printers")
async def send_printers(body: PrinterList, agent: CurrentAgent, db: Db) -> list[dict]:
    """Replace the list of installed printers. New ones stay off until the user enables them."""
    await db.scalar(select(Agent.id).where(Agent.id == agent.id).with_for_update(key_share=True))
    known = {
        p.local_name: p
        for p in await db.scalars(select(Printer).where(Printer.agent_id == agent.id))
    }
    seen = {p.local_name: p for p in body.printers}
    for name, info in seen.items():
        printer = known.get(name)
        if not printer:
            printer = Printer(
                agent_id=agent.id, local_name=name, display_name=name[:100], enabled=False
            )
            db.add(printer)
            known[name] = printer
        printer.available = True
        printer.capabilities = info.capabilities.model_dump()
        printer.status, printer.status_message = info.status, info.status_message
    for name, printer in known.items():
        if name not in seen:
            printer.available = False
    agent.version = body.version or agent.version
    await db.commit()
    return [
        {"id": p.id, "local_name": p.local_name, "enabled": p.enabled}
        for p in known.values()
        if p.available
    ]


@router.post("/jobs/claim", responses={204: {"description": "Nothing to print"}})
async def claim_job(agent: CurrentAgent, db: Db) -> dict:
    """Take the oldest waiting job. No other call can take it while the claim lasts."""
    s = get_settings()
    while True:
        job = await db.scalar(
            select(PrintJob)
            .join(PrintJob.printer)
            .where(
                Printer.agent_id == agent.id,
                Printer.enabled,
                Printer.available,
                PrintJob.state == JobState.queued,
                PrintJob.expires_at > now(),
            )
            .order_by(PrintJob.created_at)
            .limit(1)
            .with_for_update(of=PrintJob, skip_locked=True)
            .options(joinedload(PrintJob.printer), joinedload(PrintJob.document))
            .execution_options(populate_existing=True)
        )
        if not job:
            await commit(db)
            return Response(status_code=204)
        # Access may have been taken away while the job was waiting.
        allowed = await db.scalar(
            select(User.id)
            .outerjoin(
                PrinterAccess,
                (PrinterAccess.email == User.email) & (PrinterAccess.printer_id == job.printer_id),
            )
            .where(
                User.id == job.user_id,
                or_(User.id == agent.owner_id, PrinterAccess.id.is_not(None)),
            )
        )
        if allowed:
            break
        await move(db, job, JobState.cancelled, "The printer is no longer shared with you.")
        await db.flush()

    token = new_token()
    await move(db, job, JobState.claimed)
    job.attempts += 1
    job.claim_token_hash = token_hash(token)
    job.lease_expires_at = now() + timedelta(seconds=s.claim_lease_seconds)
    await commit(db)
    return {
        "job_id": job.id,
        "claim_token": token,
        "claim_seconds": s.claim_lease_seconds,
        "printer_id": job.printer_id,
        "local_name": job.printer.local_name,
        "title": job.document.filename,
        "settings": job.settings,
        "page_count": job.document.page_count,
        "download_url": storage.download_link(job.document.print_key),
    }


@router.post("/jobs/{job_id}/status")
async def report_status(job_id: uuid.UUID, body: StatusReport, agent: CurrentAgent, db: Db) -> dict:
    """Report progress.

    The PC must get a successful answer to `printing` before it sends anything to the
    printer. Repeating a report is safe, so the PC can retry when an answer gets lost.
    """
    s = get_settings()
    job = await lock_job(db, job_id)
    owner = await db.scalar(select(Printer.agent_id).join(PrintJob).where(PrintJob.id == job_id))
    if not job or owner != agent.id:
        raise not_found("Job")
    claim_ok = job.claim_token_hash is not None and hmac.compare_digest(
        job.claim_token_hash, token_hash(body.claim_token)
    )
    if not claim_ok:
        raise ApiError(409, "claim_lost", "This claim has ended. Do not print the job.")
    if body.state == JobState.cancelled and not job.cancel_requested:
        raise ApiError(409, "wrong_state", "Nobody asked to cancel this job.")
    if body.state != job.state:
        await move(db, job, JobState(body.state), body.message)
    elif body.message != job.message and job.state == JobState.printing:
        # The printer needs something, such as paper, or it does not need it any more.
        job.message = body.message
        record(db, job)
    if job.state == JobState.claimed:
        job.lease_expires_at = now() + timedelta(seconds=s.claim_lease_seconds)
    elif job.state == JobState.printing:
        job.lease_expires_at = now() + timedelta(seconds=s.printing_timeout_seconds)
    await commit(db)
    # True: remove the job from the printer if it is still there, and report `cancelled`.
    return {"state": job.state, "cancel": job.cancel_requested and job.state == JobState.printing}
