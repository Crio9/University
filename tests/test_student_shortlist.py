import pytest
from sqlalchemy import select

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
