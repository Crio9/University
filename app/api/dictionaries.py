from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.models.dictionaries import Tag
from app.schemas.dictionary import TagRead
from app.schemas.opportunity import OPPORTUNITY_TOPICS
from app.services.topics import IT_TOPICS

router = APIRouter(tags=["onboarding"])


@router.get("/tags", response_model=list[TagRead])
async def get_tags(db: AsyncSession = Depends(get_db), it_only: bool = False):
    codes = IT_TOPICS if it_only else OPPORTUNITY_TOPICS
    return (await db.scalars(select(Tag).where(Tag.code.in_(codes)).order_by(Tag.id))).all()
