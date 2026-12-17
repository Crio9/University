"""HTTP endpoints for starting and reading the student's daily shortlist."""

from html import escape

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.schemas.shortlist import CollectionRequest
from app.services.daily_shortlist import read_shortlist, start_shortlist
from app.services.shortlist_collection import collect_daily
from app.services.shortlist_demo import EXAMPLES

router = APIRouter(prefix="/student", tags=["student shortlist"])
student = Depends(require_roles("student"))


@router.post("/daily", status_code=202)
async def start_daily(
    body: CollectionRequest, request: Request, background: BackgroundTasks,
    user=student, db: AsyncSession = Depends(get_db),
):
    status, day, token = await start_shortlist(db, user.id, body, str(request.base_url).rstrip("/"))
    if token:
        background.add_task(collect_daily, user.id, day, token, body)
    return {"status": status}


@router.get("/daily")
async def daily(user=student, db: AsyncSession = Depends(get_db)):
    return await read_shortlist(db, user.id)


@router.get("/demo/{slug}", include_in_schema=False)
async def sample_post(slug: str, action: bool = False):
    if not settings.STUDENT_DEMO or slug not in EXAMPLES:
        raise HTTPException(404)

    title, _, _, description = EXAMPLES[slug]
    body = "В реальном объявлении здесь откроется форма организатора." if action else description
    link = "" if action else '<p><a href="?action=true">Открыть учебную форму</a></p>'
    return HTMLResponse(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Учебный пример</title>'
        f'<main><h1>{escape(title)}</h1><p>{escape(body)}</p>{link}</main>'
    )
