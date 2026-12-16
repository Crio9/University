from app.core.dictionaries import CANONICAL_TAGS
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import models  # noqa: F401
from app.db.base import Base
from app.services.dictionaries import sync_reference_data
@pytest.mark.asyncio
async def test_sync_reference_data_is_idempotent():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    Session = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with Session() as session:
            await sync_reference_data(session)
            await sync_reference_data(session)
            await session.commit()

            from sqlalchemy import func, select

            from app.models.dictionaries import Category, Tag

            cats = await session.execute(select(func.count()).select_from(Category))
            tags = await session.execute(select(func.count()).select_from(Tag))
            assert cats.scalar() == 5
            assert tags.scalar() == len(CANONICAL_TAGS)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_legacy_tag_keeps_id_and_gets_canonical_code():
    from sqlalchemy import select
    from app.models import Tag

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            legacy = Tag(name="Волонтерство")
            db.add(legacy)
            await db.flush()
            original_id = legacy.id
            await sync_reference_data(db)
            await sync_reference_data(db)
            tags = list(await db.scalars(select(Tag).where(Tag.code == "VOLUNTEERING")))
            assert len(tags) == 1
            assert tags[0].id == original_id
            assert tags[0].name == "Волонтёрство"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_duplicate_legacy_tag_merges_interests():
    from sqlalchemy import select
    from app.models import (
        StudentProfile,
        Tag,
        User,
        student_interests,
    )

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            await sync_reference_data(db)
            canonical = await db.scalar(select(Tag).where(Tag.code == "VOLUNTEERING"))
            legacy = Tag(name="Волонтерство")
            user = User(
                email="legacy@example.test",
                password_hash="unused",
                full_name="Legacy",
                role="student",
            )
            db.add_all([legacy, user])
            await db.flush()
            legacy_id = legacy.id
            db.add(StudentProfile(user_id=user.id))
            await db.flush()
            for tag_id in [legacy.id, canonical.id]:
                await db.execute(
                    student_interests.insert().values(student_id=user.id, tag_id=tag_id)
                )
            await sync_reference_data(db)
            assert await db.get(Tag, legacy_id) is None
            assert list(await db.scalars(select(student_interests.c.tag_id))) == [
                canonical.id
            ]
    finally:
        await engine.dispose()
