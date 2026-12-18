"""Ensure the onboarding tags exist without changing existing student accounts."""

import asyncio

from sqlalchemy import select, text

from app.db.database import AsyncSessionLocal, engine
from app.models import Tag
from app.services.topics import TAGS


async def prepare():
    async with AsyncSessionLocal.begin() as db:
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(text("SELECT pg_advisory_xact_lock(220618001)"))
        for code, name in TAGS.items():
            tag = await db.scalar(select(Tag).where(Tag.code == code))
            if tag is None:
                tag = await db.scalar(select(Tag).where(Tag.name == name))
                if tag is None:
                    tag = Tag(name=name)
                    db.add(tag)
                tag.code = code
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(prepare())
