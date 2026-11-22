"""Ingestion layer: persist raw source content idempotently.

The public entry point is :func:`ingest_raw_content`. Re-importing the same
source item must not create a duplicate, so items carrying an ``external_id``
are de-duplicated on ``(source_type, external_id)``.
"""

from __future__ import annotations

from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.raw_content import RawContent, RawContentStatus
from app.schemas.raw_content import RawContentCreate


async def ingest_raw_content(db: AsyncSession, data: RawContentCreate) -> RawContent:
    """Create (or return the existing) raw content row for the given item."""
    raw, _ = await store_raw_content(db, data)
    return raw


async def store_raw_content(db: AsyncSession, data: RawContentCreate) -> tuple[RawContent, bool]:
    if not data.external_id and data.source_url:
        identity = sha256(data.source_url.strip().encode()).hexdigest()
        data = data.model_copy(update={"external_id": "url:" + identity})
    if data.external_id is not None:
        dialect = db.get_bind().dialect.name
        insert = pg_insert if dialect == "postgresql" else sqlite_insert
        inserted_id = await db.scalar(
            insert(RawContent)
            .values(
                **data.model_dump(),
                status=RawContentStatus.PENDING.value,
            )
            .on_conflict_do_nothing(index_elements=["source_type", "external_id"])
            .returning(RawContent.id)
        )
        return (
            await db.scalars(
                select(RawContent).where(
                    RawContent.source_type == data.source_type,
                    RawContent.external_id == data.external_id,
                )
            )
        ).one(), inserted_id is not None

    raw = RawContent(
        source_type=data.source_type,
        external_id=data.external_id,
        raw_text=data.raw_text,
        source_url=data.source_url,
        source_published_at=data.source_published_at,
        ingest_metadata=data.ingest_metadata,
        status=RawContentStatus.PENDING.value,
    )
    db.add(raw)
    await db.flush()
    return raw, True


async def refresh_catalog_snapshot(db: AsyncSession, raw: RawContent, data: RawContentCreate) -> bool:
    """A changed registered source can invalidate its own unedited proposal."""
    raw = await db.scalar(select(RawContent).where(RawContent.id == raw.id).with_for_update()
                          .execution_options(populate_existing=True))
    previous = raw.ingest_metadata or {}
    incoming = data.ingest_metadata or {}
    if previous.get("catalog_source") != incoming["catalog_source"]:
        return False
    if raw.opportunity_edited is True:
        return False
    if raw.opportunity_review is not None and (
        raw.opportunity_edited is not False or raw.opportunity_review.get("status") not in ("draft", "published")
    ):
        return False
    new_timestamp = data.source_published_at is not None and raw.source_published_at is None
    if not new_timestamp and raw.raw_text == data.raw_text and raw.source_url == data.source_url and previous == incoming:
        return False
    raw.raw_text = data.raw_text
    raw.source_url = data.source_url
    raw.source_published_at = data.source_published_at or raw.source_published_at
    raw.ingest_metadata = incoming
    raw.opportunity_review = None
    raw.opportunity_edited = None
    raw.ai_result = None
    raw.processed_at = None
    raw.processing_error = None
    raw.status = RawContentStatus.PENDING.value
    return True
