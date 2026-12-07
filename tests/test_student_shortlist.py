from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import Tag
from app.models.raw_content import RawContent
from app.services.telegram_source import TelegramFetchError, TelegramMessage
from tests.test_ingest import env  # noqa: F401 - pytest fixture


SYNC_PATH = "/api/v1/student/sources/telegram/sync"


@pytest.mark.asyncio
async def test_student_collects_public_telegram_posts(env, monkeypatch):
    async def fetch(username, limit):
        assert username == "it_61job"
        assert limit == 20
        return [TelegramMessage(username, 42, "Стажировка", links=("https://example.org/apply",))]

    monkeypatch.setattr("app.api.telegram_ingest.fetch_channel_messages", fetch)
    client = env["client"]
    payload = {"username": "@IT_61JOB"}
    assert (await client.post(SYNC_PATH, json=payload)).status_code == 401
    first = await client.post(SYNC_PATH, json=payload, headers=env["student"])
    repeated = await client.post(SYNC_PATH, json=payload, headers=env["student"])
    assert first.json()["inserted"] == 1
    assert repeated.json()["duplicates"] == 1

    async with env["Session"]() as session:
        raw = (await session.scalars(select(RawContent))).one()
        assert raw.source_url == "https://t.me/it_61job/42"
        assert raw.ingest_metadata["links"] == ["https://example.org/apply"]


@pytest.mark.asyncio
async def test_student_collection_distinguishes_empty_from_unavailable(env, monkeypatch):
    async def fetch(username, limit):
        if username == "unavailable":
            raise TelegramFetchError("No preview")
        assert username == "empty_preview"
        return []

    monkeypatch.setattr("app.api.telegram_ingest.fetch_channel_messages", fetch)
    client = env["client"]
    headers = env["student"]
    empty = await client.post(SYNC_PATH, json={"username": "empty_preview"}, headers=headers)
    assert empty.status_code == 200
    assert empty.json()["received"] == 0
    failed = await client.post(SYNC_PATH, json={"username": "unavailable"}, headers=headers)
    assert failed.status_code == 502
    invalid = await client.post(SYNC_PATH, json={"username": "https://example.org/"}, headers=headers)
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_shortlist_filters_selected_sources_course_and_topic(env):
    now = datetime.now(timezone.utc)
    client, headers = env["client"], env["student"]
    shortlist = "/api/v1/student/shortlist?telegram=@IT_61JOB"
    assert (await client.get(shortlist, headers=headers)).json() == {
        "profile_complete": False, "items": [],
    }

    async with env["Session"].begin() as db:
        topic_id = await db.scalar(select(Tag.id).where(Tag.code == "AI_DATA"))
        for index, (channel, title, change) in enumerate([
            ("it_61job", "Встреча", {}),
            ("it_61job", "Практика", {"courses": [1], "action_url": "https://example.org/contact"}),
            ("it_61job", "Обсуждение", {"kind": "report"}),
            ("it_61job", "Закрытый набор", {"deadline": (now - timedelta(days=1)).isoformat()}),
            ("it_61job", "Другая тема", {"topics": ["DEVOPS"]}),
            ("other_channel", "Другая площадка", {}),
            ("itx61job", "Похожее имя", {}),
        ], start=1):
            db.add(RawContent(
                source_type="telegram", external_id=f"{channel}:{index}", raw_text=title,
                source_url=f"https://t.me/{channel}/{index}",
                opportunity_review={
                    "title": title, "type": "event", "kind": "open_call", "topics": ["AI_DATA"],
                    "status": "published", "action_url": "https://example.org/meeting",
                    "deadline": (now + timedelta(days=index)).isoformat(), **change,
                },
            ))

    profile = "/api/v1/profile/student"
    third = await client.put(profile, headers=headers, json={"course": 3, "interest_ids": [topic_id]})
    assert third.status_code == 200
    items = (await client.get(shortlist, headers=headers)).json()["items"]
    assert [(item["title"], item["action_url"]) for item in items] == [
        ("Встреча", "https://example.org/meeting"),
    ]

    first = await client.put(profile, headers=headers, json={"course": 1})
    assert first.status_code == 200
    items = (await client.get(shortlist, headers=headers)).json()["items"]
    assert [item["title"] for item in items] == ["Встреча", "Практика"]
    assert items[1]["action_url"] == "https://example.org/contact"

    async with env["Session"].begin() as db:
        for index in range(10, 14):
            db.add(RawContent(
                source_type="telegram", external_id=f"it_61job:{index}", raw_text=f"Набор {index}",
                source_url=f"https://t.me/it_61job/{index}",
                opportunity_review={
                    "title": f"Набор {index}", "type": "internship", "kind": "open_call",
                    "topics": ["AI_DATA"], "status": "published", "instructions_in_source": True,
                    "deadline": (now + timedelta(days=index)).isoformat(),
                },
            ))
    preferred = await client.put(profile, headers=headers, json={"preferred_types": ["internship"]})
    assert preferred.status_code == 200
    items = (await client.get(shortlist, headers=headers)).json()["items"]
    assert [item["title"] for item in items] == ["Набор 10", "Набор 11", "Набор 12"]
