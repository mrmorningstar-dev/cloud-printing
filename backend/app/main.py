import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .bus import get_redis
from .config import get_settings
from .db import Db, get_engine
from .deps import SESSION_COOKIE
from .errors import error_body, install_error_handlers
from .routers import agent, auth, jobs, live, pairing, printers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await get_redis().aclose()
    await get_engine().dispose()


app = FastAPI(title="Cloud Printing API", version="1", lifespan=lifespan)
install_error_handlers(app)


@app.middleware("http")
async def block_other_websites(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """CSRF protection: a change made with a session cookie must come from our own pages."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        # The API's own pages, such as /docs, are trusted too.
        own = origin is not None and origin.partition("://")[2] == request.headers.get("host")
        trusted = own or origin in get_settings().allowed_origins
        if not trusted and (origin or SESSION_COOKIE in request.cookies):
            return JSONResponse(error_body("bad_origin", "This request was blocked."), 403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Idempotency-Key"],
)

v1 = APIRouter(prefix="/v1")
for module in (auth, pairing, printers, jobs, agent, live):
    v1.include_router(module.router)
app.include_router(v1)


@app.get("/healthz", tags=["health"])
async def healthy() -> dict:
    return {"status": "ok"}


@app.get("/readyz", tags=["health"])
async def ready(db: Db) -> dict:
    await db.execute(text("SELECT 1"))
    return {"status": "ok"}
