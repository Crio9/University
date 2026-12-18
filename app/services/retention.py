"""Expire live snapshots produced since migration 0017; keep the student's source list."""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone

from sqlalchemy import null, update
from sqlalchemy.exc import SQLAlchemyError

from app.db.database import AsyncSessionLocal
from app.models.daily_shortlist import DailyShortlist
from app.services.shared_reads import current

logger = logging.getLogger("uvicorn.error")


async def expire_snapshots(db, now):
    await db.execute(update(DailyShortlist).where(
        DailyShortlist.attempts > 0,
        DailyShortlist.demo.is_(False),
        DailyShortlist.run_token.like("ai-%"),
        DailyShortlist.started_at < now - timedelta(hours=24),
        DailyShortlist.items.is_not(None),
    ).values(items=null(), report=null()).execution_options(synchronize_session=False))


async def maintain():
    while True:
        try:
            async with AsyncSessionLocal.begin() as db:
                await expire_snapshots(db, datetime.now(timezone.utc))
        except (SQLAlchemyError, OSError, TimeoutError):
            logger.warning("Snapshot cleanup unavailable; retrying next hour")
        for _ in range(60):
            await asyncio.sleep(60)
            current().expire_cache()


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(maintain())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
