"""Manage a student's daily collection and match stored cards to their profile."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.models.daily_shortlist import DailyShortlist
from app.models.prepared_catalog import PreparedCatalog
from app.models.user import User
from app.services.prepared_catalog import CATALOG_ID, PREPARED_RUN_TOKEN
from app.services.profiles import opportunity_profile_complete, student_preferences
from app.services.shortlist_demo import demo_candidates
from app.services.student_opportunities import CANDIDATES, pick_students_cards

MOSCOW = ZoneInfo("Europe/Moscow")


def collection_waiting(run, now):
    started = run.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return run.report is None and started + timedelta(
        seconds=settings.STUDENT_AI_COLLECTION_TIMEOUT_SECONDS + 65,
    ) > now


async def prepared_catalog(db):
    return await db.get(PreparedCatalog, CATALOG_ID) if settings.STUDENT_PREPARED_CATALOG else None


async def start_shortlist(db, user_id, body, origin):
    now = datetime.now(timezone.utc)
    day = now.astimezone(MOSCOW).date()
    prepared = await prepared_catalog(db) if body.preset else None
    if body.demo and not settings.STUDENT_DEMO:
        raise HTTPException(403, "Учебный пример отключён на этом стенде")
    if body.preset and prepared is None:
        raise HTTPException(503, "Готовый каталог пока не загружен.")
    if body.sources and not settings.NVIDIA_API_KEY:
        raise HTTPException(503, "NVIDIA не настроена. Выберите готовый каталог или учебный пример.")

    # Lock the parent so concurrent starts cannot both create today's row.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    # Reuse the newest snapshot instead of accumulating a copy for every day.
    run = await db.scalar(select(DailyShortlist).where(DailyShortlist.user_id == user_id)
                          .order_by(DailyShortlist.day.desc()).limit(1))
    sources = [source.model_dump(exclude_none=True) for source in body.sources]
    if run and collection_waiting(run, now):
        if body.sources and run.sources == sources:
            return "collecting", run.day, None
        raise HTTPException(409, "Предыдущий сбор ещё идёт. Дождись его завершения.")
    if run and run.day == day and body.sources and run.sources == sources:
        if run.items is not None and not body.retry:
            return "collected", day, None

    if run is None:
        run = DailyShortlist(user_id=user_id, day=day, attempts=0)
        db.add(run)
    elif run.day != day:
        run.day = day
        run.attempts = 0
    if body.sources:
        if run.attempts >= settings.STUDENT_DAILY_COLLECTION_LIMIT:
            raise HTTPException(429, "Лимит сборов на сегодня исчерпан. Новый лимит в 00:00 по Москве.")
        run.attempts += 1
    token = PREPARED_RUN_TOKEN if prepared is not None else "ai-" + uuid4().hex[:29]
    run.run_token = token
    run.started_at = now
    run.sources = sources
    run.demo = body.demo
    run.raw_ids = []
    run.items = None
    run.report = prepared.report if prepared is not None else None
    if body.demo:
        cards = demo_candidates(origin, now)
        run.items = CANDIDATES.dump_python(cards, mode="json")
        run.report = [{"source": None, "status": "ok", "received": len(cards)}]
    await db.commit()
    if prepared is not None or body.demo:
        return "collected", day, None
    return "collecting", day, token


async def read_shortlist(db, user_id):
    now = datetime.now(timezone.utc)
    day = now.astimezone(MOSCOW).date()
    run = await db.get(DailyShortlist, (user_id, day))
    saved = run or await db.scalar(select(DailyShortlist).where(DailyShortlist.user_id == user_id)
                                   .order_by(DailyShortlist.day.desc()).limit(1))
    profile, topics = await student_preferences(db, user_id)
    complete = profile is not None and opportunity_profile_complete(profile.course, topics)
    prepared = await prepared_catalog(db)
    sources = [source for source in saved.sources if source.get("platform") == "telegram"] if saved else []
    result = {
        "day": day,
        "status": "new",
        "demo_available": settings.STUDENT_DEMO,
        "ai_available": bool(settings.NVIDIA_API_KEY),
        "classifier": None,
        "demo": saved.demo if saved else False,
        "sources": sources,
        "prepared_available": prepared is not None,
        "preset": "default" if ((saved and saved.run_token == PREPARED_RUN_TOKEN) or (saved is None and prepared)) else None,
        "profile_complete": complete,
        "report": [],
        "items": [],
    }
    if run is None:
        return result
    if run.report is None:
        return result | {"status": "collecting" if collection_waiting(run, now) else "interrupted"}

    uses_prepared = run.run_token == PREPARED_RUN_TOKEN
    report = prepared.report if uses_prepared and prepared else run.report
    if (uses_prepared and prepared is None) or (not uses_prepared and run.items is None):
        return result | {"status": "interrupted", "report": report}
    result["report"] = report
    if not uses_prepared and report and (any(row.get("fatal") for row in report) or all(row["status"] == "error" for row in report)):
        return result | {"status": "error"}
    if not complete:
        return result | {"status": "profile_needed"}

    data = prepared.candidates if uses_prepared else run.items
    items = pick_students_cards(CANDIDATES.validate_python(data), profile, topics, now)
    classifier = "prepared" if uses_prepared else "demo" if run.demo else "nvidia"
    return result | {"status": "ready", "classifier": classifier, "items": items}
