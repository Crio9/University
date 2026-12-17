"""Regression coverage for the student path and the no-fallback contract."""

import json
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.database import get_db
from app.main import app
from app.models import Base, PreparedCatalog, Tag
from app.services import shortlist_collection
from app.services.ai_classifier import NVIDIAAIProvider
from app.services.shortlist_demo import demo_candidates
from app.services.student_opportunities import CANDIDATES
from app.services.telegram_source import TelegramMessage

DAILY = "/api/v1/student/daily"


@pytest_asyncio.fixture
async def student(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        db.add_all([Tag(name="Backend", code="BACKEND"), Tag(name="Old", code="NEWS")])

    async def override_db():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setattr(shortlist_collection, "AsyncSessionLocal", sessions)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            credentials = {"email": "student@example.com", "password": "studentpassword"}
            assert (await client.post("/api/v1/auth/register", json=credentials | {"full_name": "Student"})).is_success
            signed_in = await client.post("/api/v1/auth/login", json=credentials)
            client.headers["Authorization"] = "Bearer " + signed_in.json()["access_token"]
            tags = (await client.get("/api/v1/tags")).json()
            assert [tag["code"] for tag in tags] == ["BACKEND"]
            profile = await client.put("/api/v1/profile/student", json={"course": 3, "interest_ids": [tags[0]["id"]]})
            assert profile.json()["profile"]["profile_complete"]
            yield client, sessions
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_live_telegram_uses_model_and_keeps_only_verified_links(student, monkeypatch):
    client, _ = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")
    real_url = "https://example.com/apply"

    async def telegram(source, export_text):
        assert source.username == "company"
        assert export_text is None
        return [
            TelegramMessage(source.username, 1, "Backend role", datetime.now(timezone.utc), (real_url,)),
            TelegramMessage(source.username, 2, "Backend role with no valid model output"),
            TelegramMessage(source.username, 3, "Irrelevant chat"),
        ]

    async def model(self, prompt, data):
        assert len(data["posts"]) == 3
        assert data["posts"][0]["links"] == (real_url,)
        return {"items": [
            {"index": 0, "card": {"type": "junior_job", "title": "Инженер FastAPI", "topics": ["BACKEND"],
                                  "action_url": "https://unverified.example/hallucinated"}},
            {"index": 2, "card": None},
        ]}

    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    response = await client.post(DAILY, json={"sources": [{"platform": "telegram", "username": "@company"}]})
    assert response.status_code == 202

    day = (await client.get(DAILY)).json()
    assert day["classifier"] == "nvidia"
    card, = day["items"]
    assert card["title"] == "Инженер FastAPI"
    assert card["source_url"] == "https://t.me/company/1"
    assert card["action_url"] is None
    assert any(report["source"] is None and report["status"] == "error" for report in day["report"])
    assert (await client.post(DAILY + "/feedback", json={})).status_code == 404


@pytest.mark.asyncio
async def test_unavailable_model_never_creates_live_cards(student, monkeypatch):
    client, _ = student
    request = {"sources": [{"platform": "telegram", "username": "@company"}]}
    assert (await client.post(DAILY, json=request)).status_code == 503
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")

    async def telegram(source, export_text):
        return [TelegramMessage(source.username, 1, "Backend developer: open call")]

    async def unavailable(*args):
        raise TimeoutError

    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", unavailable)
    assert (await client.post(DAILY, json=request)).status_code == 202
    day = (await client.get(DAILY)).json()
    assert day["status"] == "error"
    assert not day["items"]


@pytest.mark.asyncio
async def test_prepared_and_demo_work_without_model(student, monkeypatch):
    client, sessions = student
    monkeypatch.setattr(settings, "STUDENT_DEMO", True)
    monkeypatch.setattr(settings, "STUDENT_PREPARED_CATALOG", True)
    now = datetime.now(timezone.utc)
    cards = demo_candidates("http://test", now)
    async with sessions.begin() as db:
        db.add(PreparedCatalog(id=1, prepared_at=now, candidates=CANDIDATES.dump_python(cards, mode="json"), report=[]))

    for payload, classifier in [({"preset": "default"}, "prepared"), ({"demo": True}, "demo")]:
        assert (await client.post(DAILY, json=payload)).status_code == 202
        day = (await client.get(DAILY)).json()
        assert day["classifier"] == classifier
        card, = day["items"]
        assert (await client.get(card["source_url"])).is_success


@pytest.mark.asyncio
async def test_desktop_export_yields_card_with_link_from_the_original_message(student, monkeypatch):
    client, _ = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")
    action_url = "https://example.com/apply"
    export = json.dumps({
        "name": "Private forum", "type": "private_group", "id": 12345,
        "messages": [{
            "type": "message", "id": 42, "date_unixtime": int(datetime.now(timezone.utc).timestamp()),
            "text": ["Ищем стажёра Backend: ", {"type": "link", "text": action_url}],
        }],
    })

    async def model(self, prompt, data):
        post, = data["posts"]
        assert post["links"] == (action_url,)
        return {"items": [{"index": 0, "card": {
            "type": "internship", "title": "Стажировка Backend", "topics": ["BACKEND"], "action_url": action_url,
        }}]}

    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    assert (await client.post(DAILY, json={"telegram_uploads": [export]})).status_code == 202
    day = (await client.get(DAILY)).json()
    card, = day["items"]
    assert card["action_url"] == action_url
    assert card["source_url"] is None
