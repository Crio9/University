import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import models
from app.db.base import Base
from app.db.database import get_db
from app.main import app as fastapi_app
from app.models.dictionaries import Category, Tag


@pytest.mark.asyncio
async def test_public_dictionaries():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    Session = async_sessionmaker(engine, expire_on_commit=False)

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with Session() as session:
            cat = Category(name="Возможности")
            tag1 = Tag(name="ИТ")
            tag2 = Tag(name="Карьера")
            session.add_all([cat, tag1, tag2])
            await session.commit()

        async def override_get_db():
            async with Session() as session:
                yield session

        fastapi_app.dependency_overrides[get_db] = override_get_db
        transport = ASGITransport(app=fastapi_app)

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            tags_res = await client.get("/api/v1/tags")
            assert tags_res.status_code == 200
            assert len(tags_res.json()) == 2

            cats_res = await client.get("/api/v1/categories")
            assert cats_res.status_code == 200
            assert len(cats_res.json()) == 1

    finally:
        fastapi_app.dependency_overrides.clear()
        await engine.dispose()
