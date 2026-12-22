import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from ..bus import agent_channel, announce, commit
from ..config import get_settings
from ..db import Db, now
from ..deps import CurrentUser, UserPrinter, forbidden, get_printer, printers_for
from ..errors import ApiError, not_found
from ..jobs import PrintSettings, job_view, lock_job, move, record
from ..models import (
    ACTIVE_STATES,
    Agent,
    Document,
    JobState,
    Printer,
    PrinterAccess,
    PrintJob,
    Role,
)
from .auth import Email

router = APIRouter(tags=["printers"])

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


def printer_view(up: UserPrinter) -> dict:
    p = up.printer
    view = {
        "id": p.id,
        "name": p.display_name,
        "role": up.role,
        "online": up.online,
        "enabled": p.enabled,
        "installed": p.available,
        "status": p.status,
        "status_message": p.status_message,
        "capabilities": p.capabilities,
        "max_pages_per_job": p.max_pages_per_job,
        "daily_page_limit": p.daily_page_limit,
    }
    if up.is_owner:
        view |= {"agent_id": p.agent_id, "agent_name": p.agent.name, "local_name": p.local_name}
    return view


class PrinterChange(BaseModel):
    name: Label | None = None
    enabled: bool | None = None
    # Send null to remove a limit.
    max_pages_per_job: int | None = Field(None, ge=1, le=100_000)
    daily_page_limit: int | None = Field(None, ge=1, le=100_000)


class Share(BaseModel):
    email: Email
    role: Role = Role.print


@router.get("/printers")
async def list_printers(user: CurrentUser, db: Db) -> list[dict]:
    """My printers, and those shared with me that are switched on."""
    found = await printers_for(db, user)
    return [printer_view(up) for up in found if up.can_manage or up.printer.enabled]


@router.get("/printers/{printer_id}")
async def show_printer(printer_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    return printer_view(await get_printer(db, user, printer_id))


@router.patch("/printers/{printer_id}")
async def change_printer(
    printer_id: uuid.UUID, body: PrinterChange, user: CurrentUser, db: Db
) -> dict:
    up = await get_printer(db, user, printer_id)
    if not up.can_manage:
        raise forbidden()
    p = up.printer
    if body.name is not None:
        p.display_name = body.name
    if body.enabled is not None:
        p.enabled = body.enabled
    for field in ("max_pages_per_job", "daily_page_limit"):
        if field in body.model_fields_set:
            setattr(p, field, getattr(body, field))
    announce(db, agent_channel(p.agent_id), "jobs.available")
    await commit(db)
    return printer_view(up)


@router.post("/printers/{printer_id}/test", status_code=201)
async def print_test_page(printer_id: uuid.UUID, user: CurrentUser, db: Db) -> dict:
    up = await get_printer(db, user, printer_id)
    if not up.can_manage:
        raise forbidden()
    p = up.printer
    if not p.enabled or not p.available:
        raise ApiError(409, "printer_off", "Switch the printer on first.")
    delete_by = now() + timedelta(hours=get_settings().keep_files_hours)
    document = Document(
        owner_id=user.id,
        filename="Test page",
        content_type="application/pdf",
        size_bytes=0,
        is_test_page=True,
        delete_by=delete_by,
    )
    db.add(document)
    await db.flush()
    sizes = p.capabilities.get("paper_sizes") or ["A4"]
    settings = PrintSettings(paper_size="A4" if "A4" in sizes else sizes[0])
    job = PrintJob(
        user_id=user.id,
        printer_id=p.id,
        document_id=document.id,
        idempotency_key=f"test:{uuid.uuid4()}",
        request_hash="",
        settings=settings.model_dump(),
        state=JobState.awaiting_upload,
        expires_at=delete_by,
    )
    db.add(job)
    await db.flush()
    record(db, job)
    await move(db, job, JobState.processing)
    await commit(db)
    return job_view(job, p.display_name, document)


async def owned(db: Db, user: CurrentUser, printer_id: uuid.UUID) -> Printer:
    up = await get_printer(db, user, printer_id)
    if not up.is_owner:
        raise forbidden()
    return up.printer


def share_view(share: PrinterAccess) -> dict:
    return {"id": share.id, "email": share.email, "role": share.role}


@router.get("/printers/{printer_id}/shares")
async def list_shares(printer_id: uuid.UUID, user: CurrentUser, db: Db) -> list[dict]:
    await owned(db, user, printer_id)
    shares = await db.scalars(
        select(PrinterAccess)
        .where(PrinterAccess.printer_id == printer_id)
        .order_by(PrinterAccess.email)
    )
    return [share_view(s) for s in shares]


@router.post("/printers/{printer_id}/shares", status_code=201)
async def share_printer(printer_id: uuid.UUID, body: Share, user: CurrentUser, db: Db) -> dict:
    """Share with an email address, or change the role of an existing share."""
    await owned(db, user, printer_id)
    if body.email == user.email:
        raise ApiError(422, "own_printer", "You already own this printer.")
    share = await db.scalar(
        select(PrinterAccess).where(
            PrinterAccess.printer_id == printer_id, PrinterAccess.email == body.email
        )
    )
    if share:
        share.role = body.role
    else:
        share = PrinterAccess(printer_id=printer_id, email=body.email, role=body.role)
        db.add(share)
    await db.commit()
    return share_view(share)


@router.delete("/printers/{printer_id}/shares/{share_id}", status_code=204)
async def stop_sharing(
    printer_id: uuid.UUID, share_id: uuid.UUID, user: CurrentUser, db: Db
) -> None:
    """Jobs that are still waiting are cancelled when the PC tries to take them."""
    await owned(db, user, printer_id)
    share = await db.get(PrinterAccess, share_id)
    if not share or share.printer_id != printer_id:
        raise not_found("Share")
    await db.delete(share)
    await db.commit()


@router.get("/agents")
async def list_agents(user: CurrentUser, db: Db) -> list[dict]:
    """The printer PCs connected to my account."""
    agents = await db.scalars(
        select(Agent)
        .where(Agent.owner_id == user.id, Agent.revoked_at.is_(None))
        .order_by(Agent.name)
    )
    limit = timedelta(seconds=get_settings().agent_offline_after_seconds)
    return [
        {
            "id": a.id,
            "name": a.name,
            "os": a.os,
            "version": a.version,
            "online": bool(a.last_seen_at and now() - a.last_seen_at < limit),
            "last_seen_at": a.last_seen_at,
            "created_at": a.created_at,
        }
        for a in agents
    ]


@router.delete("/agents/{agent_id}", status_code=204)
async def disconnect_agent(agent_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    agent = await db.get(Agent, agent_id, with_for_update=True)
    if not agent or agent.owner_id != user.id or agent.revoked_at:
        raise not_found("PC")
    agent.revoked_at, agent.secret_hash = now(), None
    job_ids = await db.scalars(
        select(PrintJob.id)
        .join(PrintJob.printer)
        .where(Printer.agent_id == agent.id, PrintJob.state.in_(ACTIVE_STATES))
    )
    for job_id in job_ids.all():
        job = await lock_job(db, job_id)
        if job.state == JobState.printing:
            await move(db, job, JobState.needs_attention, "The PC was disconnected while printing.")
        elif job.state in ACTIVE_STATES:
            await move(db, job, JobState.cancelled, "The printer's PC was disconnected.")
    announce(db, agent_channel(agent.id), "agent.removed")
    await commit(db)
