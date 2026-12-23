"""Regression coverage for the student path and the no-fallback contract."""

from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.database import get_db
from app.main import app
from app.models import Base, Tag
from app.services import shortlist_collection
from app.services.ai_classifier import NVIDIAAIProvider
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
async def test_live_telegram_uses_model_and_keeps_only_verified_links(student, monkeypatch, caplog):
    client, sessions = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")
    real_url = "https://example.com/apply"

    async def telegram(source):
        assert source.username == "company"
        return [
            TelegramMessage(source.username, 1, "Открыта вакансия Backend разработчика для студентов вузов", datetime.now(timezone.utc), (real_url,)),
            TelegramMessage(source.username, 2, "Открыта вакансия Backend разработчика для студентов вузов with no valid model output"),
            TelegramMessage(source.username, 3, "Регистрация на Backend митап для студентов вузов"),
        ]

    batches = []

    async def model(self, prompt, data):
        batches.append([post["text"] for post in data["posts"]])
        if len(data["posts"]) == 1:
            return {"items": [{"index": 0, "card": None}]}
        assert len(data["posts"]) == 3
        assert data["posts"][0]["link_count"] == 1 and real_url not in str(data)
        return {"items": [
            {"index": 0, "card": {"type": "junior_job", "title": "Инженер FastAPI", "topics": ["BACKEND"],
                                  "action_url": "https://unverified.example/hallucinated"}},
            {"index": 2, "card": None},
        ]}

    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    with caplog.at_level("INFO", logger="uvicorn.error.myuni.nvidia"):
        response = await client.post(DAILY, json={"sources": [{"platform": "telegram", "username": "@company"}]})
    assert response.status_code == 202

    day = (await client.get(DAILY)).json()
    assert day["classifier"] == "nvidia"
    card, = day["items"]
    assert card["title"] == "Инженер FastAPI"
    assert card["source_url"] == "https://t.me/company/1"
    assert card["action_url"] is None
    assert batches[1] == ["Открыта вакансия Backend разработчика для студентов вузов with no valid model output"]
    assert len(batches) == 2
    assert not any(report["status"] == "error" for report in day["report"])
    assert "status=card" in caplog.text and "https://t.me/company/" not in caplog.text
    assert "status=no_card" in caplog.text
    assert (await client.post(DAILY + "/feedback", json={})).status_code == 404

    # Changing tags only filters the already collected candidate set.
    async with sessions.begin() as db:
        frontend = Tag(name="Frontend", code="FRONTEND")
        db.add(frontend)
        await db.flush()
        frontend_id = frontend.id
    tags = {tag["code"]: tag["id"] for tag in (await client.get("/api/v1/tags")).json()}
    assert (await client.put("/api/v1/profile/student", json={"course": 3, "interest_ids": [frontend_id]})).is_success
    updated = (await client.get(DAILY)).json()
    assert updated["items"][0]["id"] == card["id"] and not updated.get("empty_reason")
    assert (await client.put("/api/v1/profile/student", json={"course": 3, "interest_ids": [tags["BACKEND"]]})).is_success
    assert (await client.get(DAILY)).json()["items"] == [card]
    assert len(batches) == 2


@pytest.mark.asyncio
async def test_unavailable_model_never_creates_live_cards(student, monkeypatch):
    client, _ = student
    request = {"sources": [{"platform": "telegram", "username": "@company"}]}
    assert (await client.post(DAILY, json=request)).status_code == 503
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")

    async def telegram(source):
        return [TelegramMessage(source.username, 1, "Открыта вакансия Backend разработчика для студентов вузов")]

    async def unavailable(*args):
        raise TimeoutError

    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", unavailable)
    assert (await client.post(DAILY, json=request)).status_code == 202
    day = (await client.get(DAILY)).json()
    assert day["status"] == "error"
    assert not day["items"]


@pytest.mark.asyncio
@pytest.mark.parametrize("demo,token", [(False, "prepared-catalog"), (True, "ai-old"), (False, "ai-old")])
async def test_legacy_results_are_ignored_and_replaced(student, monkeypatch, demo, token):
    from app.models.daily_shortlist import DailyShortlist
    from app.models.user import User
    from sqlalchemy import select
    client, sessions = student
    now = datetime.now(timezone.utc)
    day = (await client.get(DAILY)).json()["day"]
    async with sessions.begin() as db:
        db.add(DailyShortlist(user_id=await db.scalar(select(User.id)),
            day=datetime.fromisoformat(day).date(), started_at=now, demo=demo,
            run_token=token, sources=[], raw_ids=[], report=[{"status": "error"}], items=[{}]))
    state = (await client.get(DAILY)).json()
    assert state["status"] == "new" and not state["items"] and not state["report"]
    for payload in [{"preset": "default"}, {"demo": True}, {"sources": []}]:
        assert (await client.post(DAILY, json=payload)).status_code == 422
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fake")
    async def telegram(source):
        return [TelegramMessage(source.username, 1, "привет")]
    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    request = {"sources": [{"platform": "telegram", "username": "channel_a"}]}
    assert (await client.post(DAILY, json=request)).status_code == 202
    state = (await client.get(DAILY)).json()
    assert state["classifier"] == "nvidia" and state["sources"] == request["sources"]


@pytest.mark.asyncio
async def test_desktop_upload_is_rejected(student):
    client, _ = student
    assert (await client.post(DAILY, json={"telegram_uploads": ["{}"]})).status_code == 422


@pytest.mark.asyncio
async def test_120_posts_retry_only_results_lost_from_first_pass(monkeypatch, caplog):
    from app.services.student_classifier import classify_posts

    posts = [TelegramMessage("company", index, f"Регистрация на лекцию Python для студентов вузов {index}") for index in range(120)]
    retried = []

    async def partial_model(self, prompt, data):
        batch = data["posts"]
        if len(batch) <= 3:
            retried.extend(int(post["text"].split()[-1]) for post in batch)
        return {"items": [
            {"index": post["index"], "card": None}
            for post in batch if len(batch) <= 3 or int(post["text"].split()[-1]) < 31
        ]}

    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", partial_model)
    with caplog.at_level("INFO", logger="uvicorn.error.myuni.nvidia"):
        cards, missing = await classify_posts(posts, run_id="120-post-test")
    assert not cards and missing == 0
    assert sorted(retried) == list(range(31, 120))
    assert "nvidia_summary run=120-post-test total=120 unclassified=0" in caplog.text


@pytest.mark.asyncio
async def test_client_handles_rate_limit_and_exposes_truncated_json(monkeypatch, caplog):
    import httpx

    from app.services.ai_classifier import NVIDIAResponseError

    statuses = []

    async def respond(request):
        statuses.append(len(statuses))
        if len(statuses) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "length", "message": {"content": '{"items":['}}],
        })

    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        with pytest.raises(NVIDIAResponseError, match="truncated_json"):
            await NVIDIAAIProvider(http).complete_json("Return JSON", {})
    assert len(statuses) == 2
    assert "nvidia_http status=429" in caplog.text


@pytest.mark.asyncio
async def test_follow_public_group_to_daily_card(student, monkeypatch):
    from unittest.mock import AsyncMock
    from telethon import types
    from app.services import telegram_reader

    client, _ = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fake")
    monkeypatch.setattr(settings, "TELEGRAM_SESSION", "fake")
    monkeypatch.setattr(settings, "TELEGRAM_API_ID", "123")
    monkeypatch.setattr(settings, "TELEGRAM_API_HASH", "fake")
    now = datetime.now(timezone.utc)
    group = types.Channel(id=7, title="Backend", username="jobs_chat", megagroup=True,
                          photo=types.ChatPhotoEmpty(), date=now)
    private = types.Channel(id=8, title="Private", megagroup=True, photo=types.ChatPhotoEmpty(), date=now)
    tg = AsyncMock()
    tg.get_entity.return_value = group
    tg.return_value = types.contacts.Found(
        my_results=[], results=[types.PeerChannel(7), types.PeerChannel(8), types.PeerUser(1)],
        chats=[group, private], users=[])
    async def messages(chat, limit):
        assert chat == group
        yield types.Message(id=14, peer_id=types.PeerChannel(7), date=now, message="Приглашаем студентов вузов на Backend internship")
    tg.iter_messages = messages
    monkeypatch.setattr(telegram_reader, "TelegramClient", lambda *args, **kwargs: tg)
    monkeypatch.setattr(telegram_reader, "StringSession", lambda s: s)

    async def model(self, prompt, data):
        assert [p["text"] for p in data["posts"]] == ["Приглашаем студентов вузов на Backend internship"]
        return {"items": [{"index": 0, "card": {
            "type": "internship", "title": "Стажировка Backend", "topics": ["BACKEND"]}}]}
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    endpoint = "/api/v1/student/telegram/search"
    for query in ("группа", "@jobs_chat", "https://t.me/jobs_chat"):
        response = await client.get(endpoint, params={"q": query})
        assert response.json() == [{"username": "jobs_chat", "kind": "Группа", "title": "Backend"}]
    assert (await client.get(endpoint, params={"q": "https://example.com/abc"})).status_code == 422
    response = await client.post(DAILY, json={"sources": [{"platform": "telegram", "username": "jobs_chat"}]})
    assert response.status_code == 202
    day = (await client.get(DAILY)).json()
    assert day["items"][0]["source_url"] == "https://t.me/jobs_chat/14"
    assert day["sources"][0]["username"] == "jobs_chat"


@pytest.mark.asyncio
async def test_profile_suggestions_and_answers(student, monkeypatch):
    client, _ = student
    answers = {"goal": "Хочу провести интервью", "experience": "Пока ничего"}
    result = await client.post("/api/v1/profile/suggest", json=answers)
    assert result.json() == {"method": "local", "topics": ["USER_RESEARCH"]}
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-token")
    async def model(self, prompt, data):
        assert data["answers"] == answers
        return {"topics": ["USER_RESEARCH", "BAD_CODE", "UX", "UX"]}
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    result = await client.post("/api/v1/profile/suggest", json=answers)
    assert result.json() == {"method": "ai", "topics": ["USER_RESEARCH", "UX"]}
    profile = (await client.get("/api/v1/profile/me")).json()["profile"]
    assert not profile["goal"]
    saved = await client.put("/api/v1/profile/student", json=profile | answers)
    assert saved.json()["profile"]["goal"] == answers["goal"]


@pytest.mark.asyncio
async def test_five_accounts_share_public_work_but_keep_their_own_filters(student, monkeypatch):
    import asyncio
    client, _ = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fake")
    headers = [dict(Authorization=client.headers["Authorization"])]
    for i in range(4):
        creds = {"email": f"demo{i}@example.com", "password": "studentpassword"}
        signed = await client.post("/api/v1/auth/register", json=creds | {"full_name": "Student"})
        assert signed.is_success
        token = (await client.post("/api/v1/auth/login", json=creds)).json()["access_token"]
        headers.append({"Authorization": "Bearer " + token})
    tags = (await client.get("/api/v1/tags")).json()
    kinds = ["event", "grant", "hackathon", "internship", "junior_job"]
    labels = ["митап", "грант", "хакатон", "стажировка", "вакансия разработчика"]
    for auth, kind in zip(headers, kinds):
        result = await client.put("/api/v1/profile/student", headers=auth,
                                  json={"course": 4, "interest_ids": [tags[0]["id"]], "preferred_types": [kind]})
        assert result.is_success
    reads, calls = [], []
    async def telegram(source):
        reads.append(source.username)
        await asyncio.sleep(.05)
        return [TelegramMessage(source.username, i+1, f"Приглашаем студентов вузов. {labels[i % 5]} Backend {i}") for i in range(60)]
    async def model(self, prompt, data):
        calls.append(len(data["posts"]))
        await asyncio.sleep(.005)
        return {"items": [{"index": p["index"], "card": {
            "type": kinds[int(p["text"].split()[-1]) % 5], "title": p["text"], "topics": ["BACKEND"]}}
            for p in data["posts"]]}
    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    payload = {"sources": [{"platform": "telegram", "username": name} for name in ("source_a", "source_b")]}
    responses = await asyncio.gather(*(client.post(DAILY, headers=auth, json=payload) for auth in headers))
    assert all(r.status_code == 202 for r in responses)
    for auth, kind in zip(headers, kinds):
        result = (await client.get(DAILY, headers=auth)).json()
        assert [card["type"] for card in result["items"]] == [kind] * 3
    assert sorted(reads) == ["source_a", "source_b"]
    assert calls == [6] * 20


@pytest.mark.asyncio
async def test_daily_budget_rejects_demo_and_rolls_snapshot(student, monkeypatch):
    from app.models.daily_shortlist import DailyShortlist
    from datetime import timedelta
    from sqlalchemy import select
    client, sessions = student
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fake")
    monkeypatch.setattr(settings, "STUDENT_DAILY_COLLECTION_LIMIT", 1)
    async def telegram(source):
        return [TelegramMessage(source.username, 1, "привет")]
    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    request = {"sources": [{"platform": "telegram", "username": "channel_a"}], "retry": True}
    assert (await client.post(DAILY, json=request)).status_code == 202
    assert (await client.post(DAILY, json={"demo": True})).status_code == 422
    assert (await client.post(DAILY, json=request)).status_code == 429
    async with sessions.begin() as db:
        row = await db.scalar(select(DailyShortlist))
        row.day -= timedelta(days=1)
    assert (await client.post(DAILY, json=request)).status_code == 202
    async with sessions() as db:
        row, = (await db.scalars(select(DailyShortlist))).all()
        assert row.attempts == 1 and row.items == []


@pytest.mark.asyncio
async def test_retention_preserves_source_and_legacy_rows(student):
    from app.models.daily_shortlist import DailyShortlist
    from app.services.retention import expire_snapshots
    from datetime import timedelta
    from sqlalchemy import select
    client, sessions = student
    now = datetime.now(timezone.utc)
    sources = [{"platform": "telegram", "username": "channel_a"}]
    async with sessions.begin() as db:
        from app.models import User
        uid = await db.scalar(select(User.id))
        for days, attempts in [(0, 1), (2, 1), (3, 0)]:
            stamp = now - timedelta(days=days)
            db.add(DailyShortlist(user_id=uid, day=stamp.date(), started_at=stamp, attempts=attempts,
                                  run_token="ai-test", demo=False, sources=sources,
                                  report=[], raw_ids=[], items=[{"test": True}]))
        await db.flush()
        await expire_snapshots(db, now)
    async with sessions() as db:
        today, old, legacy = (await db.scalars(select(DailyShortlist).order_by(DailyShortlist.day.desc()))).all()
        assert old.items is None and old.report is None and old.sources == sources
        assert today.items and legacy.items


@pytest.mark.asyncio
async def test_collect_before_profile_then_rank_without_second_read(student, monkeypatch):
    client, _ = student
    credentials = {"email": "new@example.com", "password": "studentpassword"}
    await client.post("/api/v1/auth/register", json=credentials | {"full_name": "Student"})
    token = (await client.post("/api/v1/auth/login", json=credentials)).json()["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "fake")
    reads = []

    async def telegram(source):
        reads.append(source.username)
        return [TelegramMessage(source.username, 1, "Открыта регистрация на Backend хакатон для студентов вузов")]

    async def model(self, prompt, data):
        return {"items": [{"index": 0, "card": {
            "type": "hackathon", "title": "Backend", "topics": ["BACKEND"]}}]}

    monkeypatch.setattr(shortlist_collection, "read_student_source", telegram)
    monkeypatch.setattr(NVIDIAAIProvider, "complete_json", model)
    request = {"sources": [{"platform": "telegram", "username": "channel_a"}]}
    assert (await client.get(DAILY)).json()["status"] == "new"
    assert (await client.post(DAILY, json=request)).status_code == 202
    state = (await client.get(DAILY)).json()
    assert state["status"] == "profile_needed" and not state["items"]
    tag = (await client.get("/api/v1/tags")).json()[0]
    await client.put("/api/v1/profile/student", json={"course": 2, "interest_ids": [tag["id"]]})
    assert (await client.post(DAILY, json=request)).json()["status"] == "collected"
    assert (await client.get(DAILY)).json()["items"][0]["title"] == "Backend"
    assert reads == ["channel_a"]
