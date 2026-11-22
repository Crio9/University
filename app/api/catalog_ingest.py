"""Staff operations for the registered opportunity sources."""
import asyncio
from dataclasses import asdict

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.schemas.raw_content import RawContentCreate
from app.services.announcement_identity import event_key
from app.services.catalog_sources import SOURCES
from app.services.ingestion import refresh_catalog_snapshot, store_raw_content
from app.services.processing import get_processing_session_factory, process_raw_ids
from app.services.telegram_source import TelegramFetchError, fetch_channel_messages
from app.services.timepad_source import fetch_timepad

router = APIRouter(prefix="/ingest/sources", tags=["ingest"])
staff = Depends(require_roles("staff", "admin"))


class SourceSync(BaseModel):
    sources: list[str] | None = Field(default=None, min_length=1, max_length=3)
    limit: int = Field(default=5, ge=1, le=20)
    timepad_event_ids: list[int] | None = Field(default=None, min_length=1, max_length=20)


class EditorialRecord(BaseModel):
    source: str
    external_id: str = Field(min_length=1, max_length=200)
    url: HttpUrl
    title: str = Field(min_length=1, max_length=255)
    raw_text: str = Field(min_length=1, max_length=20000)
    organizer_url: HttpUrl | None = None
    published_at: AwareDatetime | None = None
    links: list[HttpUrl] = Field(default_factory=list, max_length=10)


async def fetch_records(source, limit, timepad_event_ids):
    if source.platform == "timepad":
        return await fetch_timepad(limit, timepad_event_ids)
    messages = await fetch_channel_messages(source.id, limit)
    return [RawContentCreate(
        source_type="telegram", external_id=item.external_id, source_url=item.source_url,
        source_published_at=item.published_at, raw_text=item.text,
        ingest_metadata={
            "catalog_source": source.id, "channel": item.channel, "message_id": item.message_id,
            "links": list(item.links), "channel_url": source.url,
            "organizer_url": source.url if source.id == "dstu_live" else None,
        },
    ) for item in messages]


async def persist(db, records, pending):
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


@router.get("")
async def source_registry(_=staff):
    return [asdict(source) for source in SOURCES.values()]


@router.post("/sync")
async def sync_sources(data: SourceSync, background: BackgroundTasks, _=staff,
                       db: AsyncSession = Depends(get_db),
                       sessions=Depends(get_processing_session_factory)):
    active = {key: value for key, value in SOURCES.items() if value.state == "active"}
    selected = list(dict.fromkeys(data.sources)) if data.sources else list(active)
    if any(key not in active for key in selected):
        raise HTTPException(422, "Select active sources from the registry")
    if data.timepad_event_ids and ("timepad" not in selected or min(data.timepad_event_ids) < 1):
        raise HTTPException(422, "Timepad event IDs require the Timepad source and positive IDs")
    pages = await asyncio.gather(
        *(fetch_records(active[key], data.limit, data.timepad_event_ids) for key in selected),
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
    if pending:
        background.add_task(process_raw_ids, sorted(pending), sessions)
    return report


@router.post("/editorial", status_code=201)
async def editorial_import(data: EditorialRecord, background: BackgroundTasks, _=staff,
                           db: AsyncSession = Depends(get_db),
                           sessions=Depends(get_processing_session_factory)):
    source = SOURCES.get(data.source)
    url = str(data.url)
    timepad_snapshot = data.source == "timepad" and event_key(url) == f"timepad:{data.external_id}"
    if not timepad_snapshot and (source is None or source.state != "manual" or data.url.host not in source.hosts):
        raise HTTPException(422, "Select a manual source and a matching publication URL")
    raw = RawContentCreate(
        source_type=source.platform,
        external_id=data.external_id if timepad_snapshot else f"{source.id}:{data.external_id}",
        source_url=url, source_published_at=data.published_at,
        raw_text=data.raw_text,
        ingest_metadata={
            "catalog_source": source.id, "title": data.title,
            "organizer_url": str(data.organizer_url) if data.organizer_url else None,
            "links": [str(link) for link in data.links],
            "entry_method": "editorial_snapshot",
        },
    )
    pending = set()
    result = await persist(db, [raw], pending)
    if pending:
        background.add_task(process_raw_ids, sorted(pending), sessions)
    return result
