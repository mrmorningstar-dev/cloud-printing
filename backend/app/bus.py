"""Redis: wake-up messages and rate limits.

PostgreSQL is the source of truth. If Redis is down, jobs still move, only more slowly,
because agents and the worker also check the database at regular intervals.
"""

import json
import logging
import uuid
from functools import lru_cache
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .errors import ApiError

log = logging.getLogger(__name__)

WORKER = "worker"


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, decode_responses=True, socket_connect_timeout=2)


def user_channel(user_id: uuid.UUID) -> str:
    return f"user:{user_id}"


def agent_channel(agent_id: uuid.UUID) -> str:
    return f"agent:{agent_id}"


def announce(db: AsyncSession, channel: str, type_: str, **data: Any) -> None:
    """Send a message once the current transaction is saved (see `commit`)."""
    db.info.setdefault("messages", []).append((channel, json.dumps({"type": type_, **data})))


async def commit(db: AsyncSession) -> None:
    messages = db.info.pop("messages", [])
    await db.commit()
    try:
        for channel, body in messages:
            await get_redis().publish(channel, body)
    except (RedisError, OSError):
        log.exception("could not send wake-up messages")


async def rate_limit(name: str, who: str, limit: int, per_seconds: int) -> None:
    key = f"limit:{name}:{who}"
    try:
        async with get_redis().pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, per_seconds, nx=True)
            count, _ = await pipe.execute()
    except (RedisError, OSError):
        log.exception("rate limit not checked")
        return
    if count > limit:
        raise ApiError(429, "too_many_requests", "Too many attempts. Please wait and try again.")
