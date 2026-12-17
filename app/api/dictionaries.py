from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.dictionaries import Tag
from app.schemas.dictionary import TagRead
from app.schemas.opportunity import OPPORTUNITY_TOPICS

router = APIRouter(tags=["onboarding"])


@router.get("/tags", response_model=list[TagRead])
async def get_tags(db: AsyncSession = Depends(get_db)):
    return (await db.scalars(select(Tag).where(Tag.code.in_(OPPORTUNITY_TOPICS)).order_by(Tag.id))).all()
