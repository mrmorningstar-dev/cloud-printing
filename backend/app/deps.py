"""Who is calling, and what may they do. Every access rule lives here."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated

from fastapi import Cookie, Depends, Header
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager

from .config import get_settings
from .db import Db, now
from .errors import ApiError, not_found
from .models import Agent, Printer, PrinterAccess, Role, User, WebSession
from .security import read_agent_token, token_hash

SESSION_COOKIE = "session"


@dataclass
class SignedIn:
    user: User
    session: WebSession


async def load_session(db: AsyncSession, token: str | None) -> SignedIn | None:
    if not token:
        return None
    row = (
        await db.execute(
            select(User, WebSession)
            .join(WebSession, WebSession.user_id == User.id)
            .where(WebSession.token_hash == token_hash(token), WebSession.expires_at > now())
        )
    ).first()
    return SignedIn(row[0], row[1]) if row else None


async def signed_in(db: Db, session: Annotated[str | None, Cookie()] = None) -> SignedIn:
    found = await load_session(db, session)
    if not found:
        raise ApiError(401, "not_signed_in", "Please sign in.")
    if now() - found.session.last_used_at > timedelta(minutes=5):
        found.session.last_used_at = now()
        await db.commit()
    return found


Auth = Annotated[SignedIn, Depends(signed_in)]


async def current_user(auth: Auth) -> User:
    return auth.user


CurrentUser = Annotated[User, Depends(current_user)]


async def load_agent(db: AsyncSession, authorization: str | None) -> Agent | None:
    scheme, _, token = (authorization or "").partition(" ")
    agent_id = read_agent_token(token) if scheme.lower() == "bearer" else None
    agent = await db.get(Agent, agent_id) if agent_id else None
    return agent if agent and agent.revoked_at is None else None


async def current_agent(db: Db, authorization: Annotated[str | None, Header()] = None) -> Agent:
    agent = await load_agent(db, authorization)
    if not agent:
        raise ApiError(401, "bad_agent_token", "The access token is not valid.")
    if agent.last_seen_at is None or now() - agent.last_seen_at > timedelta(seconds=30):
        agent.last_seen_at = now()
        await db.commit()
    return agent


CurrentAgent = Annotated[Agent, Depends(current_agent)]


@dataclass
class UserPrinter:
    printer: Printer
    role: str  # "owner", "manage" or "print"
    owner_name: str

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def can_manage(self) -> bool:
        return self.role in ("owner", Role.manage)

    @property
    def online(self) -> bool:
        seen, p = self.printer.agent.last_seen_at, self.printer
        limit = timedelta(seconds=get_settings().agent_offline_after_seconds)
        return bool(p.enabled and p.available and seen and now() - seen < limit)


async def printers_for(
    db: AsyncSession, user: User, printer_id: uuid.UUID | None = None
) -> list[UserPrinter]:
    """Printers this user owns or was given. Printers of disconnected PCs are left out."""
    query = (
        select(Printer, PrinterAccess.role, User.name)
        .join(Printer.agent)
        .join(User, User.id == Agent.owner_id)
        .outerjoin(
            PrinterAccess,
            (PrinterAccess.printer_id == Printer.id) & (PrinterAccess.email == user.email),
        )
        .where(Agent.revoked_at.is_(None))
        .where(or_(Agent.owner_id == user.id, PrinterAccess.id.is_not(None)))
        .options(contains_eager(Printer.agent))
        .order_by(Printer.display_name, Printer.id)
    )
    if printer_id:
        query = query.where(Printer.id == printer_id)
    return [
        UserPrinter(p, "owner" if p.agent.owner_id == user.id else role, owner_name)
        for p, role, owner_name in (await db.execute(query)).all()
    ]


async def get_printer(db: AsyncSession, user: User, printer_id: uuid.UUID) -> UserPrinter:
    found = await printers_for(db, user, printer_id)
    if not found:
        raise not_found("Printer")
    return found[0]


def forbidden() -> ApiError:
    return ApiError(403, "not_allowed", "You do not have permission to do this.")
