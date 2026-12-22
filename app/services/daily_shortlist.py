"""Manage a student's daily collection and match stored cards to their profile."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.models.daily_shortlist import DailyShortlist
from app.models.user import User
from app.services.profiles import opportunity_profile_complete, student_preferences
from app.services.student_opportunities import CANDIDATES, pick_students_cards

# Older cards lack audience evidence. Keep their sources but require a new run.
RUN_PREFIX = "ai-it1-"
MOSCOW = ZoneInfo("Europe/Moscow")


def is_personal(run):
    # Older releases also stored shared and sample results in this table.
    return not run.demo and run.run_token.startswith(RUN_PREFIX)


def collection_waiting(run, now):
    started = run.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return run.report is None and started + timedelta(
        seconds=settings.STUDENT_AI_COLLECTION_TIMEOUT_SECONDS + 65,
    ) > now


async def start_shortlist(db, user_id, body):
    now = datetime.now(timezone.utc)
    day = now.astimezone(MOSCOW).date()
    if not settings.NVIDIA_API_KEY:
        raise HTTPException(503, "Сбор подборок временно недоступен. Не настроен сервис ИИ.")

    # Lock the parent so concurrent starts cannot both create today's row.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    # Reuse the newest snapshot instead of accumulating a copy for every day.
    run = await db.scalar(select(DailyShortlist).where(DailyShortlist.user_id == user_id)
                          .order_by(DailyShortlist.day.desc()).limit(1))
    sources = [source.model_dump(exclude_none=True) for source in body.sources]
    if run and is_personal(run) and collection_waiting(run, now):
        if run.sources == sources:
            return "collecting", run.day, None
        raise HTTPException(409, "Предыдущий сбор ещё идёт. Дождись его завершения.")
    if run and is_personal(run) and run.day == day and run.sources == sources:
        if run.items is not None and not body.retry:
            return "collected", day, None

    if run is None:
        run = DailyShortlist(user_id=user_id, day=day, attempts=0)
        db.add(run)
    elif run.day != day:
        run.day = day
        run.attempts = 0
    if run.attempts >= settings.STUDENT_DAILY_COLLECTION_LIMIT:
        raise HTTPException(429, "Лимит сборов на сегодня исчерпан. Новый лимит в 00:00 по Москве.")
    run.attempts += 1
    token = RUN_PREFIX + uuid4().hex[:32 - len(RUN_PREFIX)]
    run.run_token = token
    run.started_at = now
    run.sources = sources
    run.demo = False
    run.raw_ids = []
    run.items = None
    run.report = None
    await db.commit()
    return "collecting", day, token


async def read_shortlist(db, user_id):
    now = datetime.now(timezone.utc)
    day = now.astimezone(MOSCOW).date()
    saved = await db.scalar(select(DailyShortlist).where(
        DailyShortlist.user_id == user_id,
        DailyShortlist.demo.is_(False),
        DailyShortlist.run_token.like("ai-%"),
    ).order_by(DailyShortlist.day.desc()).limit(1))
    run = saved if saved and is_personal(saved) and saved.day == day else None
    profile, topics = await student_preferences(db, user_id)
    complete = profile is not None and opportunity_profile_complete(profile.course, topics)
    sources = [source for source in saved.sources if source.get("platform") == "telegram"] if saved else []
    result = {
        "day": day,
        "status": "new",
        "ai_available": bool(settings.NVIDIA_API_KEY),
        "classifier": None,
        "sources": sources,
        "profile_complete": complete,
        "report": [],
        "items": [],
    }
    if run is None:
        return result
    if run.report is None:
        return result | {"status": "collecting" if collection_waiting(run, now) else "interrupted"}

    report = run.report
    if run.items is None:
        return result | {"status": "interrupted", "report": report}
    result["report"] = report
    if report and (any(row.get("fatal") for row in report) or all(row["status"] == "error" for row in report)):
        return result | {"status": "error"}
    if not complete:
        return result | {"status": "profile_needed"}

    excluded = set()
    items = pick_students_cards(CANDIDATES.validate_python(run.items), profile, topics, now, excluded=excluded)
    if not items:
        # Explain the last filter reached by at least one candidate.
        result["empty_reason"] = next(
            (key for key in ("levels", "types", "topics", "course", "expired") if key in excluded),
            "sources",
        )
    return result | {"status": "ready", "classifier": "nvidia", "items": items}
