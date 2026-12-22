"""One WebSocket for both sides: job updates for web pages, wake-ups for printer PCs.

Messages are hints. After connecting, or reconnecting, a client should load the current
state over HTTP, because anything sent while it was away is not repeated.
"""

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..bus import agent_channel, get_redis, user_channel
from ..config import get_settings
from ..db import now, session_factory
from ..deps import SESSION_COOKIE, load_agent, load_session
from ..models import Agent

router = APIRouter()

CHECK_SECONDS = 30
CLOSE_SIGNED_OUT = 4401


async def channel_for(ws: WebSocket) -> str | None:
    async with session_factory()() as db:
        if authorization := ws.headers.get("authorization"):
            agent = await load_agent(db, authorization)
            return agent_channel(agent.id) if agent else None
        # Browsers send cookies from any website, so the page's own address must match.
        if ws.headers.get("origin") not in get_settings().allowed_origins:
            return None
        found = await load_session(db, ws.cookies.get(SESSION_COOKIE))
        return user_channel(found.user.id) if found else None


async def still_allowed(ws: WebSocket, channel: str) -> bool:
    """Checked regularly, so that signing out or removing a PC also ends its connection."""
    kind, _, id_ = channel.partition(":")
    async with session_factory()() as db:
        if kind == "user":
            return await load_session(db, ws.cookies.get(SESSION_COOKIE)) is not None
        agent = await db.get(Agent, id_)
        if not agent or agent.revoked_at:
            return False
        agent.last_seen_at = now()
        await db.commit()
        return True


@router.websocket("/live")
async def live(ws: WebSocket) -> None:
    channel = await channel_for(ws)
    if not channel:
        await ws.close(CLOSE_SIGNED_OUT)
        return
    await ws.accept()

    async def forward() -> None:
        async with get_redis().pubsub() as pubsub:
            await pubsub.subscribe(channel)
            await ws.send_json({"type": "ready"})
            async for message in pubsub.listen():
                if message["type"] == "message":
                    await ws.send_text(message["data"])

    async def check() -> None:
        while await still_allowed(ws, channel):  # noqa: ASYNC110
            await asyncio.sleep(CHECK_SECONDS)
        await ws.close(CLOSE_SIGNED_OUT)

    async def wait_for_close() -> None:
        while True:
            await ws.receive_text()

    tasks = [asyncio.create_task(t()) for t in (forward, check, wait_for_close)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await ws.close()
