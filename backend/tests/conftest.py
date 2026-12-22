"""Tests use a real PostgreSQL and Redis, and a pretend S3 server started here.

Set TEST_DATABASE_URL and TEST_REDIS_URL to use other servers. The test database is wiped.
"""

import os
import re
import socket

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://printing:printing@localhost:5432/printing_test"
)
if "test" not in DATABASE_URL.rsplit("/", 1)[-1]:
    raise SystemExit("TEST_DATABASE_URL must name a test database, because it is wiped.")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


S3_PORT = free_port()
os.environ |= {
    "DATABASE_URL": DATABASE_URL,
    "REDIS_URL": os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/1"),
    "SECRET_KEY": "test-only-secret-key-0123456789-0123456789",
    "WEB_URL": "http://web.test",
    "COOKIE_SECURE": "false",
    "S3_ENDPOINT_URL": f"http://127.0.0.1:{S3_PORT}",
    "S3_ACCESS_KEY": "test",
    "S3_SECRET_KEY": "test",
    "PROXY_SECRET": "test-proxy-secret",
    "SMTP_HOST": "",
}

import io  # noqa: E402
import uuid  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
from moto.server import ThreadedMotoServer  # noqa: E402
from pypdf import PdfWriter  # noqa: E402

from app import mailer, storage, worker  # noqa: E402
from app.bus import get_redis  # noqa: E402
from app.db import get_engine, session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402
from app.routers import auth  # noqa: E402

ORIGIN = {"Origin": "http://web.test"}
PASSWORD = "a-long-password"


def pdf(pages: int = 1, password: str | None = None) -> bytes:
    writer, out = PdfWriter(), io.BytesIO()
    for _ in range(pages):
        writer.add_blank_page(595, 842)
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    writer.write(out)
    return out.getvalue()


@pytest.fixture(scope="session", autouse=True)
async def services():
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=S3_PORT, verbose=False)
    server.start()
    storage.prepare_bucket()
    async with get_engine().begin() as db:
        await db.run_sync(Base.metadata.drop_all)
        await db.run_sync(Base.metadata.create_all)
    yield
    await get_engine().dispose()
    server.stop()


@pytest.fixture(autouse=True)
async def clean(services):
    yield
    async with get_engine().begin() as db:
        for table in reversed(Base.metadata.sorted_tables):
            await db.execute(table.delete())
    await get_redis().flushdb()


@pytest.fixture
def mails(monkeypatch) -> list[tuple[str, str, str]]:
    sent = []

    async def fake(to: str, subject: str, body: str) -> None:
        sent.append((to, subject, body))

    monkeypatch.setattr(mailer, "send_mail", fake)
    monkeypatch.setattr(auth, "send_mail", fake)
    return sent


@pytest.fixture
async def db():
    async with session_factory()() as session:
        yield session


def link_token(mail: tuple[str, str, str]) -> str:
    return re.search(r"token=(\S+)", mail[2])[1]


class Web(httpx.AsyncClient):
    """A signed-in browser."""

    async def new_job(self, printer_id: str, content: bytes, **options) -> dict:
        body = {
            "printer_id": printer_id,
            "filename": "a.pdf",
            "content_type": "application/pdf",
            "size_bytes": len(content),
        } | options
        r = await self.post("/jobs", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
        assert r.status_code == 201, r.text
        upload = r.json()["upload"]
        async with httpx.AsyncClient() as s3:
            put = await s3.put(upload["url"], content=content, headers=upload["headers"])
        assert put.status_code == 200, put.text
        job = r.json()["job"]
        r = await self.post(f"/jobs/{job['id']}/uploaded")
        assert r.json()["state"] == "processing", r.text
        return job

    async def print(self, printer_id: str, content: bytes | None = None, **options) -> dict:
        """Send a job and let the worker check it."""
        job = await self.new_job(printer_id, content or pdf(), **options)
        await worker.process_all()
        return await self.job(job["id"])

    async def job(self, job_id: str) -> dict:
        return (await self.get(f"/jobs/{job_id}")).json()


class Pc(httpx.AsyncClient):
    """A paired printer PC."""

    async def claim(self) -> dict | None:
        r = await self.post("/agent/jobs/claim")
        return r.json() if r.status_code == 200 else None

    async def report(self, claim: dict, state: str, message: str = "") -> httpx.Response:
        body = {"claim_token": claim["claim_token"], "state": state, "message": message}
        return await self.post(f"/agent/jobs/{claim['job_id']}/status", json=body)


def client(cls=httpx.AsyncClient, **headers: str):
    transport = httpx.ASGITransport(app)
    return cls(transport=transport, base_url="http://api.test/v1", headers=headers)


@pytest.fixture
def sign_up(mails):
    async def go(name: str) -> Web:
        web = client(Web, **ORIGIN)
        email = f"{name}@example.com"
        body = {"email": email, "password": PASSWORD, "name": name}
        assert (await web.post("/auth/register", json=body)).status_code == 202
        r = await web.post("/auth/verify-email", json={"token": link_token(mails[-1])})
        assert r.status_code == 204
        r = await web.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return web

    return go


PRINTER = {
    "local_name": "HP LaserJet",
    "capabilities": {
        "color": False,
        "duplex": True,
        "paper_sizes": ["A4", "Letter"],
        "trays": ["Tray 1", "Tray 2"],
    },
}


@pytest.fixture
def pair():
    async def go(web: Web, name: str = "Shop PC") -> Pc:
        pc = client(Pc)
        pairing = (await pc.post("/pairings", json={"machine_name": name})).json()
        r = await web.post(f"/pairings/{pairing['user_code']}/approve")
        assert r.status_code == 201, r.text
        body = {"grant": "pairing", "device_code": pairing["device_code"]}
        pc.secret = (await pc.post("/agent/token", json=body)).json()["agent_secret"]
        r = await pc.post("/agent/token", json={"grant": "secret", "agent_secret": pc.secret})
        pc.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        return pc

    return go


@pytest.fixture
async def owner(sign_up) -> Web:
    return await sign_up("owner")


@pytest.fixture
async def pc(owner, pair) -> Pc:
    return await pair(owner)


@pytest.fixture
async def printer(owner, pc) -> str:
    """The id of a printer that is switched on."""
    r = await pc.put("/agent/printers", json={"printers": [PRINTER]})
    printer_id = r.json()[0]["id"]
    r = await owner.patch(f"/printers/{printer_id}", json={"enabled": True})
    assert r.json()["online"] is True
    return printer_id
