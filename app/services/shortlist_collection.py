"""Read Telegram sources and persist the cards produced by NVIDIA."""

import asyncio
import logging

from sqlalchemy import update

from app.db.database import AsyncSessionLocal
from app.models.daily_shortlist import DailyShortlist
from app.services.student_classifier import classify_posts
from app.services.student_opportunities import CANDIDATES
from app.services.student_sources import SourceUnavailable, read_student_source

logger = logging.getLogger(__name__)


async def fetch_report(source, export_text):
    info = source.model_dump(exclude_none=True)
    try:
        async with asyncio.timeout(35):
            posts = await read_student_source(source, export_text)
        return {"source": info, "status": "ok", "received": len(posts)}, posts
    except SourceUnavailable as exc:
        reason = str(exc)
    except TimeoutError:
        reason = "Источник не ответил вовремя"
    except Exception:
        logger.warning("Could not read Telegram source")
        reason = "Источник недоступен"
    return {"source": info, "status": "error", "reason": reason}, []


async def collect_daily(user_id, day, token, body):
    results = await asyncio.gather(*(
        fetch_report(source, body.telegram_exports.get(source.username)) for source in body.sources
    ))
    reports = [report for report, _ in results]
    posts = {post.external_id: post for _, batch in results for post in batch}
    cards, missing = await classify_posts(list(posts.values()), run_id=token)
    if missing:
        reports.append({
            "source": None,
            "status": "error",
            "fatal": missing == len(posts),
            "reason": f"Нет результата NVIDIA для {missing} из {len(posts)} публикаций. Можно повторить сбор.",
        })
    # The token guards against a previous job overwriting a newer request.
    async with AsyncSessionLocal.begin() as db:
        await db.execute(update(DailyShortlist).where(
            DailyShortlist.user_id == user_id,
            DailyShortlist.day == day,
            DailyShortlist.run_token == token,
        ).values(report=reports, items=CANDIDATES.dump_python(cards, mode="json")))
