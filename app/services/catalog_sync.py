"""Fetch and persist the registered sources for both Staff and scheduled sync."""

import asyncio

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.raw_content import RawContentCreate
from app.services.catalog_sources import CatalogSource, SOURCES
from app.services.ingestion import refresh_catalog_snapshot, store_raw_content
from app.services.telegram_bot_source import read_channel_messages
from app.services.telegram_source import TelegramFetchError
from app.services.timepad_source import fetch_timepad


class InvalidSourceSelection(ValueError):
    pass


async def fetch_records(source: CatalogSource, limit: int, timepad_event_ids: list[int] | None):
    if source.platform == "timepad":
        return await fetch_timepad(limit, timepad_event_ids)
    messages = await read_channel_messages(source.id, limit)
    return [RawContentCreate(
        source_type="telegram", external_id=item.external_id, source_url=item.source_url,
        source_published_at=item.published_at, raw_text=item.text,
        ingest_metadata={
            "catalog_source": source.id, "channel": item.channel, "message_id": item.message_id,
            "links": list(item.links), "channel_url": source.url,
            "organizer_url": source.url if source.id == "dstu_live" else None,
        },
    ) for item in messages]


async def persist(db: AsyncSession, records: list[RawContentCreate], pending: set[int]):
    report = {"received": len(records), "inserted": 0, "duplicates": 0, "updated": 0, "raw_ids": []}
    for record in sorted(records, key=lambda item: item.external_id):
        raw, inserted = await store_raw_content(db, record)
        report["inserted" if inserted else "duplicates"] += 1
        if not inserted and await refresh_catalog_snapshot(db, raw, record):
            report["updated"] += 1
        report["raw_ids"].append(raw.id)
        if raw.status == "pending" and raw.opportunity_review is None:
            pending.add(raw.id)
    await db.commit()
    return report


async def sync_active_sources(
    db: AsyncSession,
    *,
    limit: int,
    sources: list[str] | None = None,
    timepad_event_ids: list[int] | None = None,
):
    active = {key: value for key, value in SOURCES.items() if value.state == "active"}
    selected = list(dict.fromkeys(sources)) if sources else list(active)
    if any(key not in active for key in selected):
        raise InvalidSourceSelection("Select active sources from the registry")
    if timepad_event_ids and ("timepad" not in selected or min(timepad_event_ids) < 1):
        raise InvalidSourceSelection("Timepad event IDs require the Timepad source and positive IDs")
    pages = await asyncio.gather(
        *(fetch_records(active[key], limit, timepad_event_ids) for key in selected),
        return_exceptions=True,
    )
    report, pending = {}, set()
    for key, page in zip(selected, pages):
        if isinstance(page, httpx.TimeoutException):
            report[key] = {"status": "error", "reason": "timeout"}
        elif isinstance(page, httpx.HTTPStatusError):
            report[key] = {"status": "error", "reason": f"HTTP {page.response.status_code}"}
        elif isinstance(page, TelegramFetchError):
            report[key] = {"status": "error", "reason": str(page)}
        elif isinstance(page, Exception):
            report[key] = {"status": "error", "reason": type(page).__name__}
        elif isinstance(page, BaseException):
            raise page
        elif not page:
            report[key] = {"status": "empty", "reason": "No eligible source records returned"}
        else:
            report[key] = {"status": "ok"} | await persist(db, page, pending)
    return report, pending
