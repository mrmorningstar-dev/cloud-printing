"""Connecting a printer PC to an account, once.

1. The PC asks for a pairing: it gets a secret device code and a short code for the person.
2. The person opens the website, signs in, checks the PC's name and approves the short code.
3. The PC, which has been asking `/agent/token`, receives its permanent secret.
"""

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..bus import rate_limit
from ..config import get_settings
from ..db import Db, now
from ..deps import CurrentUser
from ..errors import ApiError
from ..models import Agent, Pairing
from ..security import make_agent_token, new_pairing_code, new_token, token_hash
from .auth import client_ip

router = APIRouter(tags=["pairing"])

POLL_SECONDS = 3


class StartPairing(BaseModel):
    machine_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    version: str = Field("", max_length=40)
    os: str = Field("", max_length=100)


class PairingGrant(BaseModel):
    grant: Literal["pairing"]
    device_code: str = Field(max_length=100)


class SecretGrant(BaseModel):
    grant: Literal["secret"]
    agent_secret: str = Field(max_length=100)


@router.post("/pairings", status_code=201)
async def start_pairing(body: StartPairing, request: Request, db: Db) -> dict:
    await rate_limit("pairing", client_ip(request), 20, 3600)
    s, device_code, user_code = get_settings(), new_token(), new_pairing_code()
    db.add(
        Pairing(
            device_code_hash=token_hash(device_code),
            user_code=user_code,
            machine_name=body.machine_name,
            version=body.version,
            os=body.os,
            expires_at=now() + timedelta(minutes=s.pairing_minutes),
        )
    )
    await db.commit()
    shown = f"{user_code[:4]}-{user_code[4:]}"
    return {
        "device_code": device_code,
        "user_code": shown,
        "approve_url": f"{s.web_url}/connect?code={shown}",
        "expires_in": s.pairing_minutes * 60,
        "poll_seconds": POLL_SECONDS,
    }


async def open_pairing(db: AsyncSession, user_id: object, code: str) -> Pairing:
    await rate_limit("pairing-code", str(user_id), 20, 600)
    pairing = await db.scalar(
        select(Pairing)
        .where(
            Pairing.user_code == code.replace("-", "").strip().upper(),
            Pairing.expires_at > now(),
            Pairing.agent_id.is_(None),
        )
        .with_for_update()
    )
    if not pairing:
        raise ApiError(404, "bad_code", "This code is not valid any more.")
    return pairing


@router.get("/pairings/{code}")
async def show_pairing(code: str, user: CurrentUser, db: Db) -> dict:
    """What the person is about to approve."""
    pairing = await open_pairing(db, user.id, code)
    return {"machine_name": pairing.machine_name, "os": pairing.os}


@router.post("/pairings/{code}/approve", status_code=201)
async def approve_pairing(code: str, user: CurrentUser, db: Db) -> dict:
    pairing = await open_pairing(db, user.id, code)
    agent = Agent(
        owner_id=user.id, name=pairing.machine_name, version=pairing.version, os=pairing.os
    )
    db.add(agent)
    await db.flush()
    pairing.agent_id = agent.id
    await db.commit()
    return {"id": agent.id, "name": agent.name}


@router.post("/agent/token")
async def agent_token(
    body: Annotated[PairingGrant | SecretGrant, Field(discriminator="grant")],
    request: Request,
    db: Db,
) -> dict:
    """Finish pairing, or exchange the PC's secret for a short-lived access token."""
    await rate_limit("agent-token", client_ip(request), 600, 600)
    answer = {}
    if isinstance(body, PairingGrant):
        pairing = await db.scalar(
            select(Pairing).where(
                Pairing.device_code_hash == token_hash(body.device_code),
                Pairing.expires_at > now(),
            )
        )
        if not pairing:
            raise ApiError(400, "pairing_expired", "The pairing code has expired.")
        if not pairing.agent_id:
            raise ApiError(400, "pairing_pending", "Waiting for approval on the website.")
        agent = await db.scalar(select(Agent).where(Agent.id == pairing.agent_id).with_for_update())
        if agent.secret_used_at or agent.revoked_at:
            raise ApiError(400, "pairing_expired", "This pairing was already used.")
        # The PC may ask again if this answer gets lost: a new secret replaces the old one
        # until the PC has used it once.
        secret = new_token()
        agent.secret_hash = token_hash(secret)
        answer["agent_secret"] = secret
    else:
        agent = await db.scalar(
            select(Agent).where(
                Agent.secret_hash == token_hash(body.agent_secret), Agent.revoked_at.is_(None)
            )
        )
        if not agent:
            raise ApiError(401, "agent_removed", "This PC was disconnected. Pair it again.")
        agent.secret_used_at = agent.secret_used_at or now()
    agent.last_seen_at = now()
    await db.commit()

    seconds = get_settings().agent_token_minutes * 60
    return answer | {
        "agent_id": agent.id,
        "access_token": make_agent_token(agent.id, seconds),
        "expires_in": seconds,
    }
