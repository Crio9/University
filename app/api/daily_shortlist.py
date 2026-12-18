"""HTTP endpoints for starting and reading the student's daily shortlist."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.schemas.shortlist import CollectionRequest
from app.services.daily_shortlist import read_shortlist, start_shortlist
from app.services.shared_reads import current
from app.services.shortlist_collection import collect_daily

router = APIRouter(prefix="/student", tags=["student shortlist"])
student = Depends(require_roles("student"))


@router.post("/daily", status_code=202)
async def start_daily(
    body: CollectionRequest, background: BackgroundTasks,
    user=student, db: AsyncSession = Depends(get_db),
):
    status, day, token = await start_shortlist(db, user.id, body)
    if token:
        background.add_task(collect_daily, user.id, day, token, body)
    return {"status": status}


@router.get("/daily")
async def daily(user=student, db: AsyncSession = Depends(get_db)):
    return await read_shortlist(db, user.id)


@router.get("/telegram/search")
async def search_telegram(q: str, user=student):
    from app.services import telegram_reader
    from app.services.student_sources import StudentSource

    query = q.strip()
    if not 3 <= len(query) <= 100:
        raise HTTPException(422, "Введи от 3 до 100 символов.")
    exact = query.startswith("@") or "/" in query
    try:
        username = StudentSource(platform="telegram", username=query).username
    except ValueError:
        if exact:
            raise HTTPException(422, "Укажи публичную ссылку t.me или @username.") from None
        username = None
    if not current().allow(("search", user.id), 20):
        raise HTTPException(429, "Слишком много поисков. Попробуй через минуту.")
    try:
        return await telegram_reader.search(settings, query, username, exact)
    except telegram_reader.ReaderError as exc:
        raise HTTPException(503, str(exc)) from None
    except TimeoutError:
        raise HTTPException(504, "Telegram не ответил вовремя.") from None
