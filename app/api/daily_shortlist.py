"""Daily collection, personalized results and student reactions."""

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.opportunities import student_preferences
from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.models import DailyShortlist, ShortlistFeedback, User
from app.services.prepared_catalog import PREPARED_RUN_TOKEN, load_prepared_catalog
from app.services.processing import get_processing_session_factory
from app.services.profiles import opportunity_profile_complete
from app.services.publication import MOSCOW
from app.services.shortlist_demo import EXAMPLES, demo_records
from app.services.student_classifier import (
    InterestSuggestions, classify_event_topics, classify_student_batch, classify_telegram_batch, suggest_student_interests,
)
from app.services.student_feed_cache import FeedBatch, get_batch, save_batch
from app.services.student_opportunities import pick_students_cards, source_candidate, utc
from app.services.student_sources import (
    DEFAULT_STUDENT_SOURCES, DONDEVCONF_URL, SourceUnavailable, StudentSource, read_student_source,
    telegram_export_payload, telegram_export_source,
)

router = APIRouter(prefix="/student", tags=["student daily shortlist"])
student = Depends(require_roles("student"))
logger = logging.getLogger(__name__)
MAX_TELEGRAM_EXPORT_BYTES = 8 * 1024 * 1024
TELEGRAM_AI_BATCH_SIZE = 8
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


async def lock_student(db, user_id):
    # A stable parent lock also serializes creation of today's row.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())


async def fetch_report(source, export_text):
    source_info = source.model_dump(exclude_none=True)
    try:
        async with asyncio.timeout(35):
            records = await read_student_source(source, export_text)
        return {"source": source_info, "status": "ok", "received": len(records)}, records
    except (TimeoutError, SourceUnavailable) as exc:
        reason = "Источник не ответил вовремя" if isinstance(exc, TimeoutError) else str(exc)
    except Exception as exc:
        logger.warning("Could not read student source %s: %s", source.platform, type(exc).__name__)
        reason = "Источник недоступен"
    return {"source": source_info, "status": "error", "reason": reason}, []


async def classify_telegram_batches(records, *, budget=None, rpm=None):
    """Keep completed model batches when another batch fails or exceeds the shared deadline."""
    proposals = {}
    starts = range(0, len(records), TELEGRAM_AI_BATCH_SIZE)
    offsets = iter(starts)
    workers = min(settings.AI_PROCESSING_CONCURRENCY, len(starts))
    request_slot = asyncio.Lock()
    next_request = 0.0

    async def pace_request():
        nonlocal next_request
        if not rpm:
            return
        clock = asyncio.get_running_loop().time
        async with request_slot:
            await asyncio.sleep(max(0, next_request - clock()))
            next_request = clock() + 60 / rpm

    async def classify():
        for start in offsets:
            batch = records[start:start + TELEGRAM_AI_BATCH_SIZE]
            for _ in range(2):
                try:
                    await pace_request()
                    labels = await classify_telegram_batch([record for _, record in batch])
                except Exception as exc:
                    logger.warning("Telegram batch classification failed: %s", type(exc).__name__)
                    continue
                proposals.update((batch[offset][0], label) for offset, label in labels.items())
                batch = [entry for offset, entry in enumerate(batch) if offset not in labels]
                if not batch:
                    break

    try:
        async with asyncio.timeout(budget if budget is not None else settings.STUDENT_AI_COLLECTION_TIMEOUT_SECONDS):
            await asyncio.gather(*(classify() for _ in range(workers)))
    except TimeoutError:
        logger.warning("Telegram classification exceeded its collection budget")
    return proposals


async def classify_live_candidates(records, now):
    eligible = [
        (index, record) for index, record in enumerate(records)
        if record.source_type == "telegram"
    ] if settings.NVIDIA_API_KEY and settings.STUDENT_TELEGRAM_AI else []
    eligible.sort(key=lambda pair: utc(pair[1].source_published_at) or datetime.min.replace(tzinfo=timezone.utc),
                  reverse=True)
    proposals = await classify_telegram_batches(eligible) if eligible else {}
    telegram_classifier = ("nvidia_telegram" if len(proposals) == len(eligible) else "fallback") if eligible else None
    candidates = []
    classifier = "rules"
    for index, record in enumerate(records):
        if index in proposals:
            proposal = proposals[index]
            candidate = source_candidate(record, now, proposal, model_classified=True) if proposal else None
            if candidate is not None:
                candidate = replace(candidate, ai_priority=proposal.priority)
        else:
            candidate = source_candidate(record, now)
        if candidate is None:
            continue
        # Only the official event adapter supplies public agenda labels for the hosted model.
        if settings.NVIDIA_API_KEY and record.source_type == "website" and record.source_url == DONDEVCONF_URL:
            published_topics = (record.ingest_metadata or {}).get("published_topics")
            if published_topics:
                try:
                    async with asyncio.timeout(12):
                        inferred = await classify_event_topics(published_topics)
                    added = tuple(topic for topic in inferred if topic not in candidate.card.topics)
                    candidate = replace(candidate, nvidia_topics=added, card=candidate.card.model_copy(
                        update={"topics": [*candidate.card.topics, *added]},
                    ))
                    classifier = "nvidia_live"
                except Exception as exc:
                    logger.warning("Student event classification failed: %s", type(exc).__name__)
                    classifier = "fallback"
        candidates.append(candidate)
    if "fallback" in (classifier, telegram_classifier):
        return candidates, "fallback"
    return candidates, telegram_classifier or classifier


async def collect_daily(user_id, day, token, body, origin, sessions):
    now = datetime.now(timezone.utc)
    classifier = "rules"
    if body.demo:
        records = demo_records(origin, now)
        reports = [{"source": None, "status": "ok", "received": len(records)}]
    else:
        results = await asyncio.gather(*(fetch_report(source, body.telegram_exports.get(source.username))
                                         for source in body.selected_sources()))
        reports = [report for report, _ in results]
        records = [record for _, batch in results for record in batch]

    if not body.demo:
        candidates, classifier = await classify_live_candidates(records, now)
    elif body.use_ai:
        try:
            async with asyncio.timeout(25):
                proposals = await classify_student_batch(records)
            candidates = [source_candidate(record, now, proposal)
                          for record, proposal in zip(records, proposals, strict=True) if proposal is not None]
            classifier = "nvidia"
        except Exception as exc:
            logger.warning("Student demo classifier failed: %s", type(exc).__name__)
            candidates = [source_candidate(record, now) for record in records]
            classifier = "fallback"
    else:
        candidates = [source_candidate(record, now) for record in records]

    async with sessions.begin() as db:
        await lock_student(db, user_id)
        run = await db.get(DailyShortlist, (user_id, day))
        if run is None or run.run_token != token:
            return

        save_batch(token, FeedBatch(day, [card for card in candidates if card], body.use_ai, classifier))
        run.report = reports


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
