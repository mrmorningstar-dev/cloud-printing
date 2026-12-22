"""The real API and worker processes, with the fake printer PC, over real connections."""

import asyncio
import contextlib
import json
import os
import sys
import uuid

import httpx
import websockets

from tools.fake_agent import FakeAgent

from .conftest import free_port, pdf


@contextlib.asynccontextmanager
async def running(*args: str):
    # A slow sweep shows that work starts from wake-ups, not from the timer.
    env = os.environ | {"SWEEP_SECONDS": "300"}
    process = await asyncio.create_subprocess_exec(sys.executable, "-m", *args, env=env)
    try:
        yield
    finally:
        process.terminate()
        await process.wait()


async def test_print_from_anywhere(owner, tmp_path, capsys):
    port = free_port()
    api, cookie = f"http://127.0.0.1:{port}", f"session={owner.cookies['session']}"
    headers = {"Origin": "http://web.test", "Cookie": cookie}
    async with (
        running("uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"),
        running("app.worker"),
        httpx.AsyncClient(base_url=f"{api}/v1", headers=headers) as web,
    ):
        async with asyncio.timeout(40):
            while True:
                with contextlib.suppress(httpx.ConnectError):
                    await web.get("/auth/me")
                    break
                await asyncio.sleep(0.2)

            agent = asyncio.create_task(FakeAgent(api, tmp_path, check_seconds=300).run())
            text = ""
            while "code=" not in text:
                await asyncio.sleep(0.1)
                text += capsys.readouterr().out
            code = text.split("code=")[1].split()[0]
            assert (await web.post(f"/pairings/{code}/approve")).status_code == 201
            while not (printers := (await web.get("/printers")).json()):  # noqa: ASYNC110
                await asyncio.sleep(0.2)
            printer = next(p for p in printers if p["name"] == "Fake Colour Laser")
            await web.patch(f"/printers/{printer['id']}", json={"enabled": True})
            await asyncio.sleep(1)  # the PC opens its live connection

            url = f"ws://127.0.0.1:{port}/v1/live"
            async with websockets.connect(url, additional_headers=headers) as live:
                assert json.loads(await live.recv()) == {"type": "ready"}
                body = {
                    "printer_id": printer["id"],
                    "filename": "ticket.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(pdf(2)),
                    "settings": {"color": True},
                }
                r = await web.post(
                    "/jobs", json=body, headers={"Idempotency-Key": str(uuid.uuid4())}
                )
                job, upload = r.json()["job"], r.json()["upload"]
                await web.put(upload["url"], content=pdf(2), headers=upload["headers"])
                await web.post(f"/jobs/{job['id']}/uploaded")
                states = []
                while not states or states[-1] != "completed":
                    states.append(json.loads(await live.recv())["state"])
            assert states == [
                "awaiting_upload", "processing", "queued", "claimed", "printing", "completed",
            ]  # fmt: skip
            assert (tmp_path / f"{job['id']}.pdf").read_bytes().startswith(b"%PDF")
            agent.cancel()

            for bad in ({"Cookie": cookie}, {"Origin": "https://evil.test", "Cookie": cookie}, {}):
                try:
                    async with websockets.connect(url, additional_headers=bad):
                        raise AssertionError("the connection should be refused")
                except websockets.InvalidStatus as e:
                    assert e.response.status_code == 403
