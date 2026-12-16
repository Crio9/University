"""Daily collection, personalized results and student reactions."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.models import DailyShortlist, ShortlistFeedback
from app.services.prepared_catalog import PREPARED_RUN_TOKEN, load_prepared_catalog
from app.services.processing import get_processing_session_factory
from app.services.profiles import opportunity_profile_complete, student_preferences
from app.services.publication import MOSCOW
from app.services.shortlist_collection import collect_daily, lock_student
from app.services.shortlist_demo import EXAMPLES
from app.services.student_classifier import InterestSuggestions, suggest_student_interests
from app.services.student_feed_cache import get_batch
from app.services.student_opportunities import pick_students_cards, utc
from app.services.student_sources import (
    DEFAULT_STUDENT_SOURCES, SourceUnavailable, StudentSource,
    telegram_export_payload, telegram_export_source,
)

router = APIRouter(prefix="/student", tags=["student daily shortlist"])
student = Depends(require_roles("student"))
logger = logging.getLogger(__name__)
MAX_TELEGRAM_EXPORT_BYTES = 8 * 1024 * 1024
COLLECTION_GRACE = timedelta(seconds=65)
DEFAULT_SOURCE_SELECTION = [source.model_dump(exclude_none=True) for source in DEFAULT_STUDENT_SOURCES]


class CollectionRequest(BaseModel):
    sources: list[StudentSource] = Field(default_factory=list, max_length=3)
    preset: Literal["default"] | None = None
    demo: bool = False
    retry: bool = False
    use_ai: bool = False
    telegram_exports: dict[str, Annotated[str, Field(max_length=MAX_TELEGRAM_EXPORT_BYTES)]] = Field(default_factory=dict, max_length=3)
    telegram_uploads: list[Annotated[str, Field(max_length=MAX_TELEGRAM_EXPORT_BYTES)]] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def validate_sources(self):
        if sum((self.demo, bool(self.sources or self.telegram_uploads), self.preset is not None)) != 1:
            raise ValueError("Выберите готовый набор, свои источники или учебный пример")
        if len(self.sources) + len(self.telegram_uploads) > 3:
            raise ValueError("Выберите до трёх источников")
        if any(source.platform == "telegram_export" for source in self.sources):
            raise ValueError("Загрузите файл истории Telegram повторно.")
        self.sources = list({(source.platform, source.username): source for source in self.sources}.values())
        telegram_names = {source.username for source in self.sources if source.platform == "telegram"}
        self.telegram_exports = {
            StudentSource(platform="telegram", username=name).username: contents
            for name, contents in self.telegram_exports.items()
        }
        if any(len(contents.encode("utf-8")) > MAX_TELEGRAM_EXPORT_BYTES
               for contents in [*self.telegram_exports.values(), *self.telegram_uploads]):
            raise ValueError("Экспорт Telegram должен быть не больше 8 МБ.")
        if not self.telegram_exports.keys() <= telegram_names:
            raise ValueError("У файла экспорта должен быть выбранный Telegram-источник")
        for contents in self.telegram_uploads:
            try:
                source = telegram_export_source(telegram_export_payload(contents))
            except SourceUnavailable as exc:
                raise ValueError(str(exc)) from exc
            if source.username in self.telegram_exports:
                raise ValueError("Для каждого чата выберите один файл истории Telegram.")
            self.sources.append(source)
            self.telegram_exports[source.username] = contents
        if self.use_ai and not self.demo:
            raise ValueError("Режим разбора учебных постов доступен только для демо")
        return self

    def selected_sources(self):
        return DEFAULT_STUDENT_SOURCES if self.preset == "default" else self.sources


class FeedbackRequest(BaseModel):
    raw_id: int = Field(gt=0, le=2**53 - 1)
    kind: Literal["opened", "clicked", "dismissed", "applied"]
    reason: str | None = Field(default=None, max_length=300)


class InterestSuggestionRequest(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=600)]


@router.post("/interest-suggestions", response_model=InterestSuggestions)
async def interest_suggestions(body: InterestSuggestionRequest, user=student):
    if not settings.NVIDIA_API_KEY:
        raise HTTPException(503, "NVIDIA не настроена на этом стенде")
    try:
        async with asyncio.timeout(15):
            return await suggest_student_interests(body.text)
    except Exception as exc:
        logger.warning("Student interest suggestion failed: %s", type(exc).__name__)
        raise HTTPException(503, "Не удалось получить подсказку. Можно выбрать интересы вручную.") from exc


def moscow_day(now):
    return now.astimezone(MOSCOW).date()


def collection_waiting(run, now):
    return run.report is None and utc(run.started_at) + timedelta(seconds=settings.STUDENT_AI_COLLECTION_TIMEOUT_SECONDS) + COLLECTION_GRACE > now


async def ranked_items(db, user_id, day, batch, profile, topics, now):
    excluded = set(await db.scalars(select(ShortlistFeedback.raw_id).where(
        ShortlistFeedback.user_id == user_id, ShortlistFeedback.day < day,
        ShortlistFeedback.kind.in_(("dismissed", "applied")),
    )))
    return pick_students_cards(batch.candidates, profile, topics, excluded, now)


@router.post("/daily", status_code=202)
async def start_daily(
    body: CollectionRequest, request: Request, background: BackgroundTasks,
    user=student, db: AsyncSession = Depends(get_db),
    sessions=Depends(get_processing_session_factory),
):
    if body.demo and not settings.STUDENT_DEMO:
        raise HTTPException(403, "Учебный пример доступен на локальном демостенде")
    if body.use_ai and not settings.NVIDIA_API_KEY:
        raise HTTPException(503, "NVIDIA не настроен на этом стенде")
    now = datetime.now(timezone.utc)
    day = moscow_day(now)
    sources = [source.model_dump(exclude_none=True) for source in body.selected_sources()]
    await lock_student(db, user.id)
    run = await db.get(DailyShortlist, (user.id, day))
    prepared = await load_prepared_catalog(db, day, now) if settings.STUDENT_PREPARED_CATALOG and body.preset else None
    if settings.STUDENT_PREPARED_CATALOG and body.preset and prepared is None:
        raise HTTPException(503, "Готовый каталог пока не загружен.")
    if not prepared and run and run.sources == sources and run.demo == body.demo and not body.telegram_exports:
        if collection_waiting(run, now):
            return {"status": "collecting"}
        batch = get_batch(run.run_token, day)
        if run.report is not None and batch and batch.ai_requested == body.use_ai and not body.retry:
            return {"status": "collected"}

    token = PREPARED_RUN_TOKEN if prepared else uuid4().hex
    if run is None:
        run = DailyShortlist(user_id=user.id, day=day)
        db.add(run)
    run.run_token = token
    run.started_at = now
    run.sources = sources
    run.demo = body.demo
    run.report = prepared[1] if prepared else None
    run.raw_ids = []
    run.profile_key = None
    run.items = None
    user_id = user.id
    await db.commit()
    if prepared:
        return {"status": "collected"}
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
    sources = saved.sources if saved else []
    prepared = await load_prepared_catalog(db, day, now) if settings.STUDENT_PREPARED_CATALOG else None
    result = {
        "day": day, "status": "new", "demo_available": settings.STUDENT_DEMO,
        "ai_available": bool(settings.NVIDIA_API_KEY), "classifier": None,
        "telegram_ai_available": bool(settings.NVIDIA_API_KEY and settings.STUDENT_TELEGRAM_AI),
        "demo": saved.demo if saved else False, "sources": sources,
        "prepared_available": prepared is not None,
        "preset": "default" if sources == DEFAULT_SOURCE_SELECTION or (run is None and prepared) else None,
        "profile_complete": complete, "report": [], "items": [],
    }
    if run is None:
        return result
    if run.report is None:
        return result | {"status": "collecting" if collection_waiting(run, now) else "interrupted"}
    report = prepared[1] if prepared and run.run_token == PREPARED_RUN_TOKEN else run.report
    result["report"] = report
    if report and all(source["status"] == "error" for source in report):
        return result | {"status": "error"}
    if not complete:
        return result | {"status": "profile_needed"}

    batch = prepared[0] if prepared and run.run_token == PREPARED_RUN_TOKEN else get_batch(run.run_token, day)
    if batch is None:
        return result | {"status": "interrupted"}
    items = await ranked_items(db, user.id, day, batch, profile, topics, now)
    item_ids = [item["id"] for item in items]
    feedback = list(await db.scalars(select(ShortlistFeedback).where(
        ShortlistFeedback.user_id == user.id, ShortlistFeedback.raw_id.in_(item_ids),
        ShortlistFeedback.kind.in_(("dismissed", "applied")),
    )))
    reactions = {event.raw_id: event.kind for event in feedback}
    result["items"] = [item | {"feedback": reactions.get(item["id"])} for item in items]
    return result | {"status": "ready", "classifier": batch.classifier}


@router.post("/daily/feedback")
async def react(body: FeedbackRequest, user=student, db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    day = moscow_day(now)
    await lock_student(db, user.id)
    run = await db.get(DailyShortlist, (user.id, day))
    batch = get_batch(run.run_token, day) if run and run.report is not None else None
    if run and run.run_token == PREPARED_RUN_TOKEN and settings.STUDENT_PREPARED_CATALOG:
        prepared = await load_prepared_catalog(db, day, now)
        batch = prepared[0] if prepared else None
    profile, topics = await student_preferences(db, user.id)
    items = await ranked_items(db, user.id, day, batch, profile, topics, now) if batch and profile else []
    if not any(item["id"] == body.raw_id for item in items):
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
