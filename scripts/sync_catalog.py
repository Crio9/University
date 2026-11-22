"""Synchronize the registered catalog sources and process a bounded pending batch."""

import argparse
import asyncio
import json
import os

from sqlalchemy import func, select

from app.core.config import settings
from app.db.database import AsyncSessionLocal, engine
from app.models import RawContent
from app.services.catalog_sync import sync_active_sources
from app.services.processing import pending_raw_ids, process_raw_ids


async def sync(limit: int) -> bool:
    try:
        async with AsyncSessionLocal() as db:
            report, pending = await sync_active_sources(db, limit=limit)
            if settings.NVIDIA_API_KEY:
                pending.update(await pending_raw_ids(db, limit=20))
        print(json.dumps(report, ensure_ascii=False), flush=True)
        source_failed = any(row["status"] == "error" for row in report.values())
        if not settings.NVIDIA_API_KEY:
            print("NVIDIA_API_KEY is unset. Imported records remain pending.")
            return not source_failed
        if not pending:
            return not source_failed

        await process_raw_ids(sorted(pending), AsyncSessionLocal)
        async with AsyncSessionLocal() as db:
            counts = dict((await db.execute(
                select(RawContent.status, func.count())
                .where(RawContent.id.in_(pending))
                .group_by(RawContent.status)
            )).all())
        print(json.dumps({"classification": counts}), flush=True)
        return not source_failed and not counts.get("failed")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=range(1, 21), default=10,
                        help="Maximum recent records per source (1–20)")
    args = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        parser.error("Export DATABASE_URL for the intended catalog database")
    raise SystemExit(0 if asyncio.run(sync(args.limit)) else 1)


if __name__ == "__main__":
    main()
