"""Classify imported source records for the opportunities catalog."""

import json
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import RawContent, RawContentStatus
from app.schemas.ai_classification import AIClassificationResult
from app.services.ai_classifier import AIProvider, NVIDIAAIProvider
from app.services.publication import classify_publication

class NeedsReview(ValueError):
    pass


class Classifier(Protocol):
    async def classify(self, raw: RawContent) -> AIClassificationResult | dict: ...


class RawContentClassifier:
    def __init__(self, provider: AIProvider):
        self.provider = provider

    async def classify(self, raw: RawContent) -> AIClassificationResult:
        metadata = raw.ingest_metadata or {}
        published_at = raw.source_published_at
        if not published_at and not metadata.get("catalog_source"):
            published_at = raw.created_at
        if published_at is not None and published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)
        return await self.provider.classify(
            title=metadata.get("title") or _derive_title(raw.raw_text),
            content=raw.raw_text,
            context={
                "source_type": raw.source_type,
                "source_url": raw.source_url,
                "links": metadata.get("links", []),
                "registration": metadata.get("registration"),
                "starts_at": metadata.get("starts_at"),
                "ends_at": metadata.get("ends_at"),
                "published_at": (
                    published_at.isoformat() if published_at is not None else None
                ),
            },
        )


def get_classifier() -> Classifier | None:
    return RawContentClassifier(NVIDIAAIProvider()) if settings.NVIDIA_API_KEY else None


def validate_payload(payload) -> AIClassificationResult:
    return AIClassificationResult.model_validate(payload)


async def process_raw_content(
    db: AsyncSession, raw: RawContent, *, skip_locked=False
) -> RawContent:
    await db.flush()
    # Serialize retries and workers. Refresh the ORM object after waiting for a lock.
    locked = await db.scalar(
        select(RawContent)
        .where(RawContent.id == raw.id)
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )
    if locked is None:
        return raw
    raw = locked
    if raw.opportunity_review is not None or raw.status == RawContentStatus.PROCESSED.value:
        return raw

    classifier = get_classifier()
    if classifier is None:
        raw.status = RawContentStatus.PENDING.value
        raw.processing_error = None
        raw.processed_at = None
        await db.flush()
        return raw

    raw.ai_result = None
    try:
        payload = await classifier.classify(raw)
        if isinstance(payload, AIClassificationResult):
            payload = payload.model_dump(mode="json")
        if isinstance(payload, dict):
            raw.ai_result = json.loads(json.dumps(payload, default=str))
        result = validate_payload(payload)
        if result.opportunity is not None:
            raw.opportunity_review = classify_publication(raw, result.opportunity).model_dump(mode="json")
            raw.opportunity_edited = False
            raw.status = RawContentStatus.PROCESSED.value
            raw.processing_error = None
            raw.processed_at = datetime.now(timezone.utc)
            await db.flush()
            return raw
        raise NeedsReview("No student opportunity identified")
    except NeedsReview as exc:
        raw.status = RawContentStatus.NEEDS_REVIEW.value
        raw.processing_error = str(exc)[:2000]
    except Exception as exc:
        raw.status = RawContentStatus.FAILED.value
        raw.processing_error = f"{type(exc).__name__}: {exc}"[:2000]
    raw.processed_at = datetime.now(timezone.utc)
    await db.flush()
    return raw


def _derive_title(text):
    return next(
        (line.strip()[:80] for line in text.splitlines() if line.strip()), "Публикация"
    )
