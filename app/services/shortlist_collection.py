"""Collect and classify source records for a student's daily shortlist."""

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import settings
from app.models import DailyShortlist, User
from app.services.shortlist_demo import demo_records
from app.services.student_classifier import (
    classify_event_topics,
    classify_student_batch,
    classify_telegram_batch,
)
from app.services.student_feed_cache import FeedBatch, save_batch
from app.services.student_opportunities import source_candidate, utc
from app.services.student_sources import DONDEVCONF_URL, SourceUnavailable, read_student_source

logger = logging.getLogger(__name__)
TELEGRAM_AI_BATCH_SIZE = 8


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
