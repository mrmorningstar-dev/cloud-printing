"""Background worker: checks uploaded files, ends stale jobs and deletes files.

Run as many as needed. They share work through PostgreSQL row locks.
"""

import asyncio
import json
import logging
import signal
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path

from redis.exceptions import RedisError
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import joinedload

from . import storage
from .bus import WORKER, commit, get_redis
from .config import get_settings
from .db import get_engine, now, session_factory
from .jobs import PrintSettings, count_pages, lock_job, move, pages_today
from .models import (
    ACTIVE_STATES,
    Agent,
    Document,
    EmailToken,
    JobState,
    Pairing,
    Printer,
    PrintJob,
    WebSession,
)

log = logging.getLogger("worker")

PROCESS_LEASE = timedelta(minutes=5)
CONVERT_TIMEOUT = 90
MAX_PROCESS_ATTEMPTS = 3
S = JobState


class Rejected(Exception):
    """The file or the request cannot be printed. The text is shown to the user."""


async def run_convert(task: dict) -> int:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.convert",
        json.dumps(task),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=Path(__file__).parent.parent,
        env={"PYTHONDONTWRITEBYTECODE": "1"},  # no secrets for this process
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), CONVERT_TIMEOUT)
    except TimeoutError:
        raise Rejected("The file took too long to read.") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode != 0:
        log.warning("convert ended with %s: %s", process.returncode, err.decode()[-500:])
        raise Rejected("The file cannot be read.")
    result = json.loads(out)
    if "error" in result:
        raise Rejected(result["error"])
    return result["pages"]


async def prepare_file(document: Document, printer_name: str) -> int:
    """Make the checked PDF and return its page count."""
    if document.page_count is not None:
        return document.page_count  # a retry of a file that was already checked
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "in"), Path(folder, "out.pdf")
        task = {
            "kind": "test" if document.is_test_page else document.content_type,
            "source": str(source),
            "target": str(target),
            "max_pages": get_settings().max_pages,
            "printer": printer_name,
        }
        if not document.is_test_page:
            size = await storage.size_of(document.upload_key)
            if size is None or size > get_settings().max_upload_bytes:
                raise Rejected("The uploaded file is missing or too large.")
            await storage.download(document.upload_key, source)
        pages = await run_convert(task)
        await storage.upload(target, document.print_key)
    return pages


async def process_one() -> bool:
    """Check the next uploaded file. Returns False when there is nothing to do."""
    async with session_factory()() as db:
        job = await db.scalar(
            select(PrintJob)
            .where(
                PrintJob.state == S.processing,
                or_(PrintJob.lease_expires_at.is_(None), PrintJob.lease_expires_at < now()),
            )
            .order_by(PrintJob.created_at)
            .limit(1)
            .with_for_update(of=PrintJob, skip_locked=True)
            .options(joinedload(PrintJob.document), joinedload(PrintJob.printer))
        )
        if not job:
            return False
        if job.attempts >= MAX_PROCESS_ATTEMPTS:
            await move(db, job, S.rejected, "The file could not be prepared.")
            await commit(db)
            return True
        job.attempts += 1
        job.lease_expires_at = now() + PROCESS_LEASE
        document, printer_name = job.document, job.printer.display_name
        await db.commit()

        pages, problem = None, None
        try:
            pages = await prepare_file(document, printer_name)
        except Rejected as e:
            problem = str(e)

        # The printer row lock makes the daily limit exact when several jobs arrive together.
        printer = await db.scalar(
            select(Printer)
            .where(Printer.id == job.printer_id)
            .with_for_update(of=Printer, key_share=True)
            .options(joinedload(Printer.agent, innerjoin=True))
            .execution_options(populate_existing=True)
        )
        job = await lock_job(db, job.id)
        if job.state != S.processing:
            return True  # cancelled in the meantime
        if pages is not None:
            document.page_count = pages
            try:
                job.pages = count_pages(PrintSettings.model_validate(job.settings), pages)
                await check_limits(db, job, printer)
            except (ValueError, Rejected) as e:
                problem = str(e)
        if problem:
            await move(db, job, S.rejected, problem)
        else:
            job.attempts = 0  # from here it counts claims by the PC
            await move(db, job, S.queued)
        await commit(db)
        return True


async def check_limits(db, job: PrintJob, printer: Printer) -> None:
    if job.user_id == printer.agent.owner_id:
        return
    if printer.max_pages_per_job and job.pages > printer.max_pages_per_job:
        raise Rejected(f"This printer allows {printer.max_pages_per_job} pages per job.")
    if printer.daily_page_limit:
        used = await pages_today(db, job.user_id, printer.id)
        if used + job.pages > printer.daily_page_limit:
            left = max(0, printer.daily_page_limit - used)
            raise Rejected(f"You have {left} pages left on this printer today.")


async def end_stale_jobs() -> None:
    s = get_settings()
    async with session_factory()() as db:
        ids = await db.scalars(
            select(PrintJob.id).where(
                PrintJob.state.in_(ACTIVE_STATES),
                or_(
                    PrintJob.state.in_([S.claimed, S.printing])
                    & (PrintJob.lease_expires_at < now()),
                    PrintJob.state.in_([S.awaiting_upload, S.queued])
                    & (PrintJob.expires_at < now()),
                ),
            )
        )
        for job_id in ids.all():
            job = await lock_job(db, job_id)
            lease_over = job.lease_expires_at is not None and job.lease_expires_at < now()
            if job.state == S.claimed and lease_over:
                if job.attempts >= s.max_claim_attempts:
                    await move(db, job, S.failed, "The printer's PC could not start this job.")
                else:
                    await move(
                        db, job, S.queued, "The PC stopped responding. Waiting to try again."
                    )
            elif job.state == S.printing and lease_over:
                await move(
                    db,
                    job,
                    S.needs_attention,
                    "The PC stopped responding while printing. Check the printer before you retry.",
                )
            elif job.state in (S.awaiting_upload, S.queued) and job.expires_at < now():
                await move(db, job, S.expired, "The job waited too long and was removed.")
            await commit(db)


async def delete_files() -> None:
    async with session_factory()() as db:
        while True:
            document = await db.scalar(
                select(Document)
                .where(Document.deleted_at.is_(None), Document.delete_by <= now())
                .order_by(Document.delete_by)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if not document:
                return
            await storage.delete(document.upload_key, document.print_key)
            document.deleted_at = now()
            await db.commit()


async def tidy_up() -> None:
    async with session_factory()() as db:
        await db.execute(delete(WebSession).where(WebSession.expires_at < now()))
        await db.execute(delete(EmailToken).where(EmailToken.expires_at < now()))
        await db.execute(delete(Pairing).where(Pairing.expires_at < now()))
        # Approved on the website, but the PC never collected its secret.
        await db.execute(
            delete(Agent).where(
                Agent.secret_used_at.is_(None), Agent.created_at < now() - timedelta(days=1)
            )
        )
        await db.commit()


async def process_all() -> None:
    while await process_one():
        pass


async def run_step(step: Callable[[], Awaitable[None]]) -> None:
    try:
        await step()
    except Exception:
        log.exception("%s failed; it will run again", step.__name__)


async def run_worker(stop: asyncio.Event) -> None:
    wake = asyncio.Event()

    async def listen() -> None:
        while True:
            try:
                async with get_redis().pubsub() as pubsub:
                    await pubsub.subscribe(WORKER)
                    async for _ in pubsub.listen():
                        wake.set()
            except (RedisError, OSError):
                log.warning("Redis is not available; checking the database on a timer")
                await asyncio.sleep(5)

    async def repeat(*steps: Callable[[], Awaitable[None]]) -> None:
        while True:
            for step in steps:
                await run_step(step)
            await asyncio.sleep(get_settings().sweep_seconds)

    async def on_wake() -> None:
        while True:
            try:
                await asyncio.wait_for(wake.wait(), get_settings().sweep_seconds)
            except TimeoutError:
                pass
            wake.clear()
            await run_step(process_all)
            await run_step(delete_files)

    # Stale jobs are checked in their own loop, so a slow file cannot hold them up.
    tasks = [asyncio.create_task(t) for t in (listen(), on_wake(), repeat(end_stale_jobs, tidy_up))]
    log.info("worker started")
    await stop.wait()
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    await get_redis().aclose()
    await get_engine().dispose()


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    await run_worker(stop)


if __name__ == "__main__":
    asyncio.run(main())
