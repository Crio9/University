"""Read Telegram sources and persist the cards produced by NVIDIA."""

import asyncio
import logging

from sqlalchemy import update

from app.services.shared_reads import current
from app.db.database import AsyncSessionLocal
from app.models.daily_shortlist import DailyShortlist
from app.services.student_classifier import classify_posts
from app.services.student_opportunities import CANDIDATES
from app.services.student_sources import SourceUnavailable, read_student_source

logger = logging.getLogger(__name__)


async def fetch_report(source):
    info = source.model_dump(exclude_none=True)
    try:
        async with asyncio.timeout(35):
            posts = await current().once(("history", source.username), lambda: read_student_source(source))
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
        fetch_report(source) for source in body.sources
    ))
    reports = [report for report, _ in results]
    # Stable source order lets students selecting the same channels share one run.
    posts = {post.external_id: post for _, batch in sorted(
        results, key=lambda pair: pair[0]["source"]["username"]
    ) for post in batch}
    stats = {}
    cards, missing = await classify_posts(list(posts.values()), run_id=token, diagnostics=stats)
    if posts:
        reports.append({"source": None, "status": "ok", "received": len(posts),
                        "cards": len(cards), "missing": missing, **stats})
    if missing:
        reasons = []
        for error, count in stats["errors"].items():
            label = {"request_timeout": "тайм-аут", "collection_timeout": "истекло время сбора",
                     "http_429": "лимит запросов", "network_error": "ошибка сети",
                     "http_401": "ошибка ключа", "http_403": "нет доступа"}.get(error)
            reasons.append(f"{label or ('HTTP ' + error[5:] if error.startswith('http_') else 'неполный или некорректный ответ')} — {count}")
        reports.append({
            "source": None,
            "status": "error",
            "fatal": not cards and not stats["outcomes"].get("no_card"),
            "reason": f"NVIDIA не разобрала {missing} из {len(posts)} публикаций ({', '.join(reasons)}). Повтори сбор.",
        })
    # The token guards against a previous job overwriting a newer request.
    async with AsyncSessionLocal.begin() as db:
        await db.execute(update(DailyShortlist).where(
            DailyShortlist.user_id == user_id,
            DailyShortlist.day == day,
            DailyShortlist.run_token == token,
        ).values(report=reports, items=CANDIDATES.dump_python(cards, mode="json", exclude_defaults=True)))
