from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.dictionaries import Category, Tag
from app.models.university import University
from app.schemas.dictionary import CategoryRead, TagRead
from app.schemas.university import UniversityRead
from app.services.university import sync_university_structure

router = APIRouter(tags=["dictionaries"])


@router.get("/tags", response_model=list[TagRead])
async def get_tags(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Tag).order_by(Tag.id.asc()))
    return result.scalars().all()


@router.get("/categories", response_model=list[CategoryRead])
async def get_categories(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Category).order_by(Category.id.asc()))
    return result.scalars().all()


@router.get("/universities", response_model=list[UniversityRead])
async def get_universities(code: str | None = Query(default=None, max_length=32),
                           db: AsyncSession = Depends(get_db)):
    """Canonical structure for students to pick a StudyGroup (FR-1.11)."""
    await sync_university_structure(db)
    await db.commit()
    query = select(University).order_by(University.id.asc())
    if code is not None:
        query = query.where(University.code == code)
    return (await db.scalars(query)).all()
