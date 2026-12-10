import json
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.models import RawContent, TelegramChannelPost
from app.services import telegram_bot, telegram_bot_source
from app.services.student_sources import read_telegram
from tests.test_ingest import env  # noqa: F401 - pytest fixture

CHANNEL = {"type": "channel", "username": "RNDTechEvents"}
NOW = int(datetime.now(timezone.utc).timestamp())
POST = {
    "chat": CHANNEL,
    "message_id": 42,
    "date": NOW,
    "caption": "🚀 https://example.org/register ссылка",
    "caption_entities": [
        {"type": "url", "offset": 3, "length": 28},
        {"type": "text_link", "url": "https://example.org/event"},
        {"type": "text_link", "url": "tg://private"},
    ],
}


def forwarded(user_id):
    return {
        "update_id": 9,
        "message": {
            "from": {"id": user_id}, "chat": {"type": "private"},
            "text": "Вакансия Junior Backend",
            "forward_origin": {"type": "channel", "chat": CHANNEL, "message_id": 40, "date": NOW - 60},
        },
    }


def test_bot_parses_captions_and_authenticates_forwards():
    channels, forwarders = {"rndtechevents"}, {101}
    direct = telegram_bot.parse_bot_post({"update_id": 10, "channel_post": POST}, channels, forwarders)
    assert direct.message.external_id == "rndtechevents:42"
    assert direct.message.links == ("https://example.org/register", "https://example.org/event")
    assert direct.message.source_url == "https://t.me/rndtechevents/42"

    assert telegram_bot.parse_bot_post(forwarded(102), channels, forwarders) is None
    assert telegram_bot.parse_bot_post(forwarded(101), {"other"}, forwarders) is None
    message = telegram_bot.parse_bot_post(forwarded(101), channels, forwarders).message
    assert message.external_id == "rndtechevents:40"
    assert message.published_at.timestamp() == NOW - 60


@pytest.mark.asyncio
async def test_bot_retries_database_and_serves_verified_posts(env, monkeypatch):
    sessions = env["Session"]
    monkeypatch.setattr(settings, "TELEGRAM_USE_BOT", True)
    monkeypatch.setattr(telegram_bot_source, "AsyncSessionLocal", sessions)

    async def forbid_preview(*args, **kwargs):
        pytest.fail("Bot mode called the public HTML reader")

    monkeypatch.setattr(telegram_bot_source, "fetch_channel_messages", forbid_preview)
    original = {"update_id": 10, "channel_post": POST}
    edited = {"update_id": 11, "edited_channel_post": {**POST, "caption": "Митап по аналитике", "edit_date": NOW,
                                                      "caption_entities": []}}
    offsets = []

    async def handler(request):
        data = json.loads(request.content)
        offsets.append(data.get("offset"))
        assert data["allowed_updates"] == list(telegram_bot.UPDATE_TYPES)
        async with sessions() as db:
            count = await db.scalar(select(func.count()).select_from(TelegramChannelPost))
        if len(offsets) < 3:
            assert count == 0
            return httpx.Response(200, json={"ok": True, "result": [forwarded(101), original, edited]})
        assert count == 2
        if len(offsets) == 4:
            # The first worker stopped before Telegram acknowledged its offset.
            return httpx.Response(200, json={"ok": True, "result": [original, edited]})
        raise StopAsyncIteration

    store = telegram_bot.store_bot_posts
    fail_once = True

    async def simulate_commit_failure(db, posts):
        nonlocal fail_once
        await store(db, posts)
        if fail_once:
            fail_once = False
            raise OperationalError(None, None, OSError("database offline"))

    waits = []

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(telegram_bot, "store_bot_posts", simulate_commit_failure)
    monkeypatch.setattr(telegram_bot, "asyncio", SimpleNamespace(sleep=sleep))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        for _ in range(2):
            with pytest.raises(StopAsyncIteration):
                await telegram_bot.poll_bot(client, "123:test-token", {"rndtechevents"}, {101}, sessions)
    assert waits == [1]
    assert offsets == [None, None, 12, None, 12]

    records = await read_telegram("rndtechevents")
    assert [record.external_id for record in records] == ["rndtechevents:40", "rndtechevents:42"]
    assert records[-1].raw_text == "Митап по аналитике"
    assert records[-1].source_published_at.timestamp() == NOW
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(RawContent)) == 0

    response = await env["client"].post(
        "/api/v1/ingest/sync", headers=env["staff"], json={"channel": "rndtechevents"},
    )
    assert response.is_success
    assert response.json()["inserted"] == 2


@pytest.mark.asyncio
async def test_polling_honors_retry_after_without_logging_token(caplog, monkeypatch):
    attempts, waits = [], []

    def handler(request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 22}})
        raise StopAsyncIteration

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(telegram_bot, "asyncio", SimpleNamespace(sleep=sleep))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(StopAsyncIteration):
            await telegram_bot.poll_bot(client, "123:test-token", {"rndtechevents"}, set(), None)
    assert waits == [22]
    assert "Bot API HTTP 429" in caplog.text
    assert "test-token" not in caplog.text
