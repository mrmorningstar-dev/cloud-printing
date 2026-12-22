import asyncio
import io
import uuid
from datetime import timedelta

import httpx
import pytest
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import update

from app import storage, worker
from app.db import now
from app.models import Document, PrintJob

from .conftest import pdf


async def make_stale(db, job_id: str) -> None:
    past = now() - timedelta(seconds=1)
    await db.execute(update(PrintJob).where(PrintJob.id == job_id).values(lease_expires_at=past))
    await db.commit()
    await worker.end_stale_jobs()


async def files_left(job_id: str, db) -> list[int | None]:
    document = (await db.get(PrintJob, job_id)).document_id
    doc = await db.get(Document, document)
    return [await storage.size_of(k) for k in (doc.upload_key, doc.print_key)]


async def test_full_job(owner, pc, printer, db):
    settings = {"copies": 2, "duplex": "long_edge", "page_range": "1-2, 4"}
    job = await owner.print(printer, pdf(5), settings=settings)
    assert (job["state"], job["page_count"], job["printed_pages"]) == ("queued", 5, 6)

    claim = await pc.claim()
    assert claim["local_name"] == "HP LaserJet" and claim["settings"]["copies"] == 2
    assert await pc.claim() is None  # nobody can take it twice
    async with httpx.AsyncClient() as http:
        file = (await http.get(claim["download_url"])).content
    assert len(PdfReader(io.BytesIO(file)).pages) == 5

    for state in ("claimed", "printing", "printing", "completed", "completed"):  # repeats are safe
        assert (await pc.report(claim, state)).status_code == 200
    job = await owner.job(job["id"])
    assert [e["state"] for e in job["events"]] == [
        "awaiting_upload", "processing", "queued", "claimed", "printing", "completed",
    ]  # fmt: skip
    assert any(await files_left(job["id"], db))
    await worker.delete_files()
    assert await files_left(job["id"], db) == [None, None]


async def test_printer_messages_reach_the_user(owner, pc, printer):
    job = await owner.print(printer)
    claim = await pc.claim()
    await pc.report(claim, "printing")
    for _ in range(2):
        await pc.report(claim, "printing", "Out of paper.")
    job = await owner.job(job["id"])
    assert (job["state"], job["message"]) == ("printing", "Out of paper.")
    assert [e["message"] for e in job["events"]].count("Out of paper.") == 1
    await pc.report(claim, "printing")
    assert (await owner.job(job["id"]))["message"] == ""


async def test_all_print_settings_reach_the_pc(owner, pc, printer):
    settings = {
        "copies": 2,
        "color": False,
        "duplex": "short_edge",
        "paper_size": "Letter",
        "orientation": "landscape",
        "page_range": "1-5",
        "scale": "custom",
        "scale_percent": 80,
        "pages_per_sheet": 2,
        "collate": False,
        "quality": "high",
        "tray": "Tray 2",
    }
    job = await owner.print(printer, pdf(6), settings=settings)
    assert job["printed_pages"] == 6  # 5 pages fill 3 sides, twice
    assert (await pc.claim())["settings"] == settings


async def test_double_tap_prints_once(owner, printer):
    body = {
        "printer_id": printer,
        "filename": "a.pdf",
        "content_type": "application/pdf",
        "size_bytes": 10,
    }
    key = {"Idempotency-Key": "same-key-123"}
    answers = await asyncio.gather(*(owner.post("/jobs", json=body, headers=key) for _ in range(5)))
    assert {r.json()["job"]["id"] for r in answers} == {answers[0].json()["job"]["id"]}
    assert sorted(r.status_code for r in answers) == [200, 200, 200, 200, 201]
    r = await owner.post("/jobs", json=body | {"size_bytes": 11}, headers=key)
    assert r.json()["error"]["code"] == "key_reused"


def picture(mode: str, kind: str) -> bytes:
    out = io.BytesIO()
    Image.new(mode, (400, 200)).save(out, kind)
    return out.getvalue()


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (picture("RGB", "JPEG"), "image/jpeg"),
        (picture("RGBA", "PNG"), "image/png"),
        (pdf(1, password=""), "application/pdf"),  # opens without a password
    ],
)
async def test_accepted_files(owner, printer, content, kind):
    assert (await owner.print(printer, content, content_type=kind))["state"] == "queued"


@pytest.mark.parametrize(
    ("content", "options", "message"),
    [
        (b"not a pdf", {}, "damaged"),
        (pdf(1, password="secret"), {}, "password"),
        (pdf(501), {}, "limit is 500"),
        (b"\x89PNG broken", {"content_type": "image/png"}, "damaged"),
        (pdf(2), {"settings": {"page_range": "2-3"}}, "only 2 pages"),
    ],
)
async def test_rejected_files(owner, printer, content, options, message, db):
    job = await owner.print(printer, content, **options)
    assert job["state"] == "rejected" and message in job["message"]
    await worker.delete_files()
    assert await files_left(job["id"], db) == [None, None]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"settings": {"color": True}}, 422),  # not a colour printer
        ({"settings": {"paper_size": "A3"}}, 422),
        ({"settings": {"tray": "Tray 9"}}, 422),
        ({"settings": {"scale": "custom", "scale_percent": 500}}, 422),
        ({"settings": {"pages_per_sheet": 3}}, 422),
        ({"settings": {"page_range": "3-1"}}, 422),
        ({"settings": {"page_range": "0"}}, 422),
        ({"settings": {"copies": 0}}, 422),
        ({"content_type": "text/html"}, 422),
        ({"size_bytes": 51 * 1024 * 1024}, 413),
        ({"printer_id": str(uuid.uuid4())}, 404),
    ],
)
async def test_refused_requests(owner, printer, change, status):
    body = {
        "printer_id": printer,
        "filename": "a.pdf",
        "content_type": "application/pdf",
        "size_bytes": 10,
    }
    r = await owner.post("/jobs", json=body | change, headers={"Idempotency-Key": "k" * 10})
    assert r.status_code == status, r.text


async def test_lost_before_printing_goes_back_to_the_queue(owner, pc, printer, db):
    job = await owner.print(printer)
    old = await pc.claim()
    await make_stale(db, job["id"])
    assert (await owner.job(job["id"]))["state"] == "queued"
    # The slow PC wakes up: it must be told not to print.
    assert (await pc.report(old, "printing")).json()["error"]["code"] == "claim_lost"
    new = await pc.claim()
    assert new["job_id"] == old["job_id"]
    assert (await pc.report(old, "printing")).status_code == 409
    assert (await pc.report(new, "printing")).status_code == 200


async def test_gives_up_after_several_claims(owner, pc, printer, db):
    job = await owner.print(printer)
    for _ in range(5):
        assert await pc.claim()
        await make_stale(db, job["id"])
    assert (await owner.job(job["id"]))["state"] == "failed"


async def test_lost_while_printing_never_reprints_by_itself(owner, pc, printer, db):
    job = await owner.print(printer)
    claim = await pc.claim()
    await pc.report(claim, "printing")
    await make_stale(db, job["id"])
    assert (await owner.job(job["id"]))["state"] == "needs_attention"
    assert await pc.claim() is None
    assert (await pc.report(claim, "queued")).status_code == 409
    # The PC comes back online and reports what really happened.
    assert (await pc.report(claim, "completed")).status_code == 200
    assert (await owner.job(job["id"]))["state"] == "completed"


async def test_retry_reuses_the_file(owner, pc, printer, db):
    job = await owner.print(printer, pdf(3))
    claim = await pc.claim()
    await pc.report(claim, "printing")
    await pc.report(claim, "failed", "Paper jam")
    failed = await owner.job(job["id"])
    assert (failed["message"], failed["can_retry"]) == ("Paper jam", True)
    await worker.delete_files()

    key = {"Idempotency-Key": "retry-key-1"}
    first = await owner.post(f"/jobs/{job['id']}/retry", headers=key)
    again = await owner.post(f"/jobs/{job['id']}/retry", headers=key)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json()["job"]["id"] == again.json()["job"]["id"] != job["id"]
    await worker.process_all()
    claim = await pc.claim()
    assert claim["job_id"] == first.json()["job"]["id"] and claim["page_count"] == 3


async def test_retry_after_the_file_is_deleted(owner, pc, printer, db):
    job = await owner.print(printer)
    claim = await pc.claim()
    await pc.report(claim, "failed")
    await db.execute(update(Document).values(delete_by=now()))
    await db.commit()
    r = await owner.post(f"/jobs/{job['id']}/retry", headers={"Idempotency-Key": "retry-key-1"})
    assert r.status_code == 410


async def test_cancel(owner, pc, printer):
    waiting = await owner.print(printer)
    assert (await owner.post(f"/jobs/{waiting['id']}/cancel")).json()["state"] == "cancelled"
    assert await pc.claim() is None

    claimed = await owner.print(printer)
    claim = await pc.claim()
    await owner.post(f"/jobs/{claimed['id']}/cancel")
    assert (await pc.report(claim, "printing")).status_code == 409  # so nothing prints


async def test_cancel_while_printing(owner, pc, printer):
    job = await owner.print(printer)
    claim = await pc.claim()
    assert (await pc.report(claim, "printing")).json() == {"state": "printing", "cancel": False}
    # Only the user can cancel, not the PC by itself.
    assert (await pc.report(claim, "cancelled")).status_code == 409

    asked = (await owner.post(f"/jobs/{job['id']}/cancel")).json()
    assert (asked["state"], asked["cancel_requested"], asked["can_cancel"]) == (
        "printing",
        True,
        False,
    )
    assert (await owner.post(f"/jobs/{job['id']}/cancel")).status_code == 200  # a second tap
    assert (await pc.report(claim, "printing", "Out of paper.")).json()["cancel"] is True
    assert (await pc.report(claim, "cancelled", "Cancelled by you.")).status_code == 200
    assert (await owner.job(job["id"]))["state"] == "cancelled"


async def test_cancel_can_be_too_late(owner, pc, printer):
    job = await owner.print(printer)
    claim = await pc.claim()
    await pc.report(claim, "printing")
    await owner.post(f"/jobs/{job['id']}/cancel")
    await pc.report(claim, "completed")
    assert (await owner.job(job["id"]))["state"] == "completed"


async def test_waiting_jobs_expire(owner, printer, db):
    job = await owner.print(printer)
    await db.execute(update(PrintJob).values(expires_at=now()))
    await db.commit()
    await worker.end_stale_jobs()
    assert (await owner.job(job["id"]))["state"] == "expired"


async def test_nobody_else_can_touch_a_job(owner, pc, printer, sign_up, pair):
    job = await owner.print(printer)
    other = await sign_up("other")
    other_pc = await pair(other, "Other PC")
    assert await other_pc.claim() is None
    assert (await other.get(f"/jobs/{job['id']}")).status_code == 404
    for action in ("cancel", "uploaded", "retry"):
        r = await other.post(
            f"/jobs/{job['id']}/{action}", headers={"Idempotency-Key": "other-key"}
        )
        assert r.status_code == 404
    claim = await pc.claim()
    assert (await other_pc.report(claim, "completed")).status_code == 404
    assert (await other.get("/jobs")).json()["jobs"] == []


async def test_limits_for_shared_printers(owner, pc, printer, sign_up):
    friend = await sign_up("friend")
    await owner.post(f"/printers/{printer}/shares", json={"email": "friend@example.com"})
    limits = {"max_pages_per_job": 4, "daily_page_limit": 6}
    await owner.patch(f"/printers/{printer}", json=limits)
    assert "4 pages per job" in (await friend.print(printer, pdf(5)))["message"]
    assert (await friend.print(printer, pdf(4)))["state"] == "queued"
    assert "2 pages left" in (await friend.print(printer, pdf(3)))["message"]
    assert (await owner.print(printer, pdf(9)))["state"] == "queued"  # owners have no limit


async def test_daily_limit_with_jobs_at_the_same_moment(owner, printer, sign_up):
    friend = await sign_up("friend")
    await owner.post(f"/printers/{printer}/shares", json={"email": "friend@example.com"})
    await owner.patch(f"/printers/{printer}", json={"daily_page_limit": 3})
    jobs = [await friend.new_job(printer, pdf(2)) for _ in range(3)]
    await asyncio.gather(*(worker.process_all() for _ in range(3)))
    states = sorted([(await friend.job(j["id"]))["state"] for j in jobs])
    assert states == ["queued", "rejected", "rejected"]


async def test_losing_access_cancels_waiting_jobs(owner, pc, printer, sign_up):
    friend = await sign_up("friend")
    url = f"/printers/{printer}/shares"
    share = (await owner.post(url, json={"email": "friend@example.com"})).json()
    job = await friend.print(printer)
    mine = await owner.print(printer)
    await owner.delete(f"{url}/{share['id']}")
    assert (await pc.claim())["job_id"] == mine["id"]
    assert (await friend.job(job["id"]))["state"] == "cancelled"


async def test_switched_off_printer(owner, pc, printer):
    job = await owner.print(printer)
    await owner.patch(f"/printers/{printer}", json={"enabled": False})
    assert await pc.claim() is None
    await owner.patch(f"/printers/{printer}", json={"enabled": True})
    assert (await pc.claim())["job_id"] == job["id"]


async def test_test_page(owner, pc, printer):
    r = await owner.post(f"/printers/{printer}/test")
    assert r.status_code == 201, r.text
    await worker.process_all()
    claim = await pc.claim()
    assert (claim["title"], claim["page_count"]) == ("Test page", 1)


async def test_history_pages(owner, printer):
    ids = [(await owner.print(printer))["id"] for _ in range(3)]
    first = (await owner.get("/jobs", params={"limit": 2})).json()
    rest = (await owner.get("/jobs", params={"limit": 2, "before": first["next_before"]})).json()
    assert [j["id"] for j in first["jobs"] + rest["jobs"]] == ids[::-1]
    assert rest["next_before"] is None
