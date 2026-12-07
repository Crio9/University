"""Daily collection, personalized results and student reactions."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.opportunities import student_preferences
from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.models import DailyShortlist, RawContent, ShortlistFeedback, User
from app.services.ingestion import store_raw_content
from app.services.processing import get_processing_session_factory
from app.services.profiles import opportunity_profile_complete
from app.services.publication import MOSCOW
from app.services.shortlist_demo import EXAMPLES, demo_records
from app.services.student_opportunities import extracted_card, pick_students_cards, utc
from app.services.student_sources import SourceUnavailable, StudentSource, read_student_source

router = APIRouter(prefix="/student", tags=["student daily shortlist"])
student = Depends(require_roles("student"))
logger = logging.getLogger(__name__)
COLLECTION_TTL = timedelta(minutes=2)


class CollectionRequest(BaseModel):
    sources: list[StudentSource] = Field(default_factory=list, max_length=3)
    demo: bool = False
    retry: bool = False

    @model_validator(mode="after")
    def validate_sources(self):
        if self.demo == bool(self.sources):
            raise ValueError("Выберите от одного до трёх источников или учебный пример")
        self.sources = list({(source.platform, source.username): source for source in self.sources}.values())
        return self


class FeedbackRequest(BaseModel):
    raw_id: int = Field(gt=0)
    kind: Literal["opened", "clicked", "dismissed", "applied"]
    reason: str | None = Field(default=None, max_length=300)


def moscow_day(now):
    return now.astimezone(MOSCOW).date()


def collection_waiting(run, now):
    return run.report is None and utc(run.started_at) + COLLECTION_TTL > now


async def lock_student(db, user_id):
    # A stable parent lock also serializes creation of today's row.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())


async def fetch_report(source):
    try:
        async with asyncio.timeout(35):
            records = await read_student_source(source)
        return {"source": source.model_dump(), "status": "ok", "received": len(records)}, records
    except (TimeoutError, SourceUnavailable) as exc:
        reason = "Источник не ответил вовремя" if isinstance(exc, TimeoutError) else str(exc)
    except Exception:
        logger.exception("Could not read student source %s", source.platform)
        reason = "Источник недоступен"
    return {"source": source.model_dump(), "status": "error", "reason": reason}, []


async def collect_daily(user_id, day, token, body, origin, sessions):
    if body.demo:
        records = demo_records(origin, datetime.now(timezone.utc))
        results = [({"source": None, "status": "ok", "received": len(records)}, records)]
    else:
        results = await asyncio.gather(*(fetch_report(source) for source in body.sources))
    async with sessions.begin() as db:
        await lock_student(db, user_id)
        run = await db.get(DailyShortlist, (user_id, day))
        if run is None or run.run_token != token:
            return

        raw_ids = set()
        for _, records in results:
            for record in sorted(records, key=lambda item: (item.source_type, item.external_id)):
                metadata = dict(record.ingest_metadata or {}, student_collection=True)
                record = record.model_copy(update={"ingest_metadata": metadata})
                raw, inserted = await store_raw_content(db, record)
                if not inserted and (raw.ingest_metadata or {}).get("student_collection") and not raw.opportunity_review:
                    raw.raw_text = record.raw_text
                    raw.source_url = record.source_url
                    raw.source_published_at = record.source_published_at
                    raw.ingest_metadata = metadata
                if body.demo:
                    raw.status = "processed"
                raw_ids.add(raw.id)

        run.raw_ids = sorted(raw_ids)
        run.report = [report for report, _ in results]


@router.post("/daily", status_code=202)
async def start_daily(
    body: CollectionRequest, request: Request, background: BackgroundTasks,
    user=student, db: AsyncSession = Depends(get_db),
    sessions=Depends(get_processing_session_factory),
):
    if body.demo and not settings.STUDENT_DEMO:
        raise HTTPException(403, "Учебный пример доступен на локальном демостенде")
    now = datetime.now(timezone.utc)
    day = moscow_day(now)
    sources = [source.model_dump() for source in body.sources]
    await lock_student(db, user.id)
    run = await db.get(DailyShortlist, (user.id, day))
    if run and run.sources == sources and run.demo == body.demo:
        if collection_waiting(run, now):
            return {"status": "collecting"}
        if run.report is not None and not body.retry:
            return {"status": "collected"}

    token = uuid4().hex
    if run is None:
        run = DailyShortlist(user_id=user.id, day=day)
        db.add(run)
    run.run_token = token
    run.started_at = now
    run.sources = sources
    run.demo = body.demo
    run.report = None
    run.raw_ids = []
    run.profile_key = None
    run.items = None
    user_id = user.id
    await db.commit()
    background.add_task(collect_daily, user_id, day, token, body, str(request.base_url).rstrip("/"), sessions)
    return {"status": "collecting"}


@router.get("/daily")
async def daily(user=student, db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    day = moscow_day(now)
    await lock_student(db, user.id)
    run = await db.get(DailyShortlist, (user.id, day))
    saved = run or await db.scalar(select(DailyShortlist).where(DailyShortlist.user_id == user.id)
                                   .order_by(DailyShortlist.day.desc()).limit(1))
    profile, topics = await student_preferences(db, user.id)
    complete = profile is not None and opportunity_profile_complete(profile.course, topics)
    result = {
        "day": day, "status": "new", "demo_available": settings.STUDENT_DEMO,
        "demo": saved.demo if saved else False, "sources": saved.sources if saved else [],
        "profile_complete": complete, "report": [], "items": [],
    }
    if run is None:
        return result
    if run.report is None:
        return result | {"status": "collecting" if collection_waiting(run, now) else "interrupted"}
    result["report"] = run.report
    if all(report["status"] == "error" for report in run.report):
        return result | {"status": "error"}
    if not complete:
        return result | {"status": "profile_needed"}

    key = repr((profile.course, sorted(topics), sorted(profile.preferred_types or [])))
    if run.items is None or run.profile_key != key:
        excluded = set(await db.scalars(select(ShortlistFeedback.raw_id).where(
            ShortlistFeedback.user_id == user.id, ShortlistFeedback.day < day,
            ShortlistFeedback.kind.in_(("dismissed", "applied")),
        )))
        records = list(await db.scalars(select(RawContent).where(RawContent.id.in_(run.raw_ids))))
        run.items = jsonable_encoder(pick_students_cards(records, profile, topics, excluded, now))
        run.profile_key = key

    item_ids = [item["id"] for item in run.items]
    records = {raw.id: raw for raw in await db.scalars(select(RawContent).where(RawContent.id.in_(item_ids)))}
    feedback = list(await db.scalars(select(ShortlistFeedback).where(
        ShortlistFeedback.user_id == user.id, ShortlistFeedback.raw_id.in_(item_ids),
        ShortlistFeedback.kind.in_(("dismissed", "applied")),
    )))
    reactions = {event.raw_id: event.kind for event in feedback}
    result["items"] = [
        item | {"feedback": reactions.get(item["id"])}
        for item in run.items if item["id"] in records and extracted_card(records[item["id"]], now) is not None
    ]
    await db.commit()
    return result | {"status": "ready"}


@router.post("/daily/feedback")
async def react(body: FeedbackRequest, user=student, db: AsyncSession = Depends(get_db)):
    day = moscow_day(datetime.now(timezone.utc))
    await lock_student(db, user.id)
    run = await db.get(DailyShortlist, (user.id, day))
    if not run or not any(item["id"] == body.raw_id for item in run.items or []):
        raise HTTPException(404, "Карточка отсутствует в сегодняшней подборке")
    event = await db.get(ShortlistFeedback, (user.id, body.raw_id, body.kind))
    if body.kind in ("dismissed", "applied"):
        opposite = "applied" if body.kind == "dismissed" else "dismissed"
        other = await db.get(ShortlistFeedback, (user.id, body.raw_id, opposite))
        if other:
            await db.delete(other)
    if event is None:
        event = ShortlistFeedback(user_id=user.id, raw_id=body.raw_id, kind=body.kind, day=day)
        db.add(event)
    if body.kind == "dismissed":
        event.reason = (body.reason or "").strip() or None
    await db.commit()
    return {"feedback": body.kind}


@router.get("/demo/{slug}", include_in_schema=False)
async def sample_post(slug: str, action: bool = False):
    if not settings.STUDENT_DEMO or slug not in EXAMPLES:
        raise HTTPException(404)
    from html import escape

    title, description = EXAMPLES[slug]
    body = "В реальном объявлении здесь откроется форма или контакт организатора." if action else description
    link = "" if action else '<p><a href="?action=true">Открыть учебную форму</a></p>'
    return HTMLResponse(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Учебный пример</title>'
        f'<main><p>Учебный пример · Площадка ДГТУ</p><h1>{escape(title)}</h1><p>{escape(body)}</p>{link}</main></html>'
    )
