"""Staff operations for the registered opportunity sources."""
from dataclasses import asdict

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.schemas.raw_content import RawContentCreate
from app.services.announcement_identity import event_key
from app.services.catalog_sources import SOURCES
from app.services.catalog_sync import InvalidSourceSelection, persist, sync_active_sources
from app.services.processing import get_processing_session_factory, process_raw_ids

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


@router.get("")
async def source_registry(_=staff):
    return [asdict(source) for source in SOURCES.values()]


@router.post("/sync")
async def sync_sources(data: SourceSync, background: BackgroundTasks, _=staff,
                       db: AsyncSession = Depends(get_db),
                       sessions=Depends(get_processing_session_factory)):
    try:
        report, pending = await sync_active_sources(
            db, limit=data.limit, sources=data.sources, timepad_event_ids=data.timepad_event_ids,
        )
    except InvalidSourceSelection as exc:
        raise HTTPException(422, str(exc)) from exc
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
