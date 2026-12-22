"""A pretend printer PC, for testing the backend without a printer or Windows.

It follows the same rules the real Windows program will: pair once, keep a live
connection, claim a job, announce `printing` before touching the printer, and
remember what it already printed. "Printing" means saving the PDF in a folder.

    uv run python -m tools.fake_agent --api http://localhost:8000
"""

import argparse
import asyncio
import contextlib
import json
from pathlib import Path

import httpx
import websockets

PRINTERS = [
    {
        "local_name": "Fake Colour Laser",
        "capabilities": {
            "color": True,
            "duplex": True,
            "paper_sizes": ["A4", "A3", "Letter"],
            "trays": ["Tray 1", "Tray 2"],
        },
    },
    {
        "local_name": "Fake Mono Inkjet",
        "capabilities": {"color": False, "duplex": False, "paper_sizes": ["A4"]},
    },
]


class FakeAgent:
    def __init__(self, api: str, folder: Path, check_seconds: float, seconds: float = 0):
        self.http = httpx.AsyncClient(base_url=f"{api}/v1", timeout=30)
        self.live_url = api.replace("http", "ws", 1) + "/v1/live"
        self.folder, self.check_seconds, self.seconds = folder, check_seconds, seconds
        self.secret_file, self.record_file = folder / "secret.txt", folder / "started.json"
        self.token = ""
        self.wake = asyncio.Event()

    async def pair(self) -> None:
        r = await self.http.post("/pairings", json={"machine_name": "Fake PC", "os": "Test"})
        r.raise_for_status()
        pairing = r.json()
        print(f"Approve this PC: {pairing['approve_url']}", flush=True)
        while True:
            await asyncio.sleep(pairing["poll_seconds"])
            body = {"grant": "pairing", "device_code": pairing["device_code"]}
            r = await self.http.post("/agent/token", json=body)
            if r.is_success:
                self.secret_file.write_text(r.json()["agent_secret"])
                return
            if r.json()["error"]["code"] != "pairing_pending":
                r.raise_for_status()

    async def renew(self) -> None:
        body = {"grant": "secret", "agent_secret": self.secret_file.read_text()}
        r = await self.http.post("/agent/token", json=body)
        r.raise_for_status()
        self.token = r.json()["access_token"]

    async def call(self, method: str, path: str, **kwargs) -> httpx.Response:
        for _ in range(2):
            headers = {"Authorization": f"Bearer {self.token}"}
            r = await self.http.request(method, path, headers=headers, **kwargs)
            if r.status_code != 401:
                break
            await self.renew()
        return r

    async def report(self, job: dict, state: str, message: str = "") -> bool:
        body = {"claim_token": job["claim_token"], "state": state, "message": message}
        r = await self.call("POST", f"/agent/jobs/{job['job_id']}/status", json=body)
        return r.is_success

    async def print_job(self, job: dict) -> None:
        async with httpx.AsyncClient(timeout=30) as storage:
            file = await storage.get(job["download_url"])
        if not file.is_success:
            await self.report(job, "failed", "The file could not be downloaded.")
            return
        # Written to disk first, so that a crash after this point never prints twice.
        started = json.loads(self.record_file.read_text()) if self.record_file.exists() else []
        if job["job_id"] in started or not await self.report(job, "printing"):
            return
        self.record_file.write_text(json.dumps([*started, job["job_id"]]))
        await asyncio.sleep(self.seconds)
        (self.folder / f"{job['job_id']}.pdf").write_bytes(file.content)
        await self.report(job, "completed")
        print(f"Printed {job['title']!r} on {job['local_name']}", flush=True)

    async def listen(self) -> None:
        while True:
            with contextlib.suppress(OSError, websockets.WebSocketException):
                headers = {"Authorization": f"Bearer {self.token}"}
                async with websockets.connect(self.live_url, additional_headers=headers) as ws:
                    async for _ in ws:
                        self.wake.set()
            await asyncio.sleep(2)
            with contextlib.suppress(httpx.HTTPError):
                await self.renew()

    async def run(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.secret_file.exists():
            await self.pair()
        await self.renew()
        r = await self.call("PUT", "/agent/printers", json={"printers": PRINTERS})
        r.raise_for_status()
        print("Connected. Waiting for jobs.", flush=True)
        listener = asyncio.create_task(self.listen())
        try:
            while True:
                while (r := await self.call("POST", "/agent/jobs/claim")).status_code == 200:
                    await self.print_job(r.json())
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.wake.wait(), self.check_seconds)
                self.wake.clear()
        finally:
            listener.cancel()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--folder", type=Path, default=Path("fake-agent"))
    parser.add_argument("--check-seconds", type=float, default=60)
    parser.add_argument("--seconds", type=float, default=0, help="how long each job prints")
    args = parser.parse_args()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(FakeAgent(args.api, args.folder, args.check_seconds, args.seconds).run())
