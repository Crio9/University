from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from telethon import errors, functions, types

from app.core.config import settings
from app.models import Tag
from app.services import student_sources
from app.services.student_sources import SourceUnavailable, StudentSource, read_telegram
from app.services.telegram_history import TelegramHistory, TelegramHistoryTemporarilyUnavailable
from app.services.telegram_source import TelegramFetchError, TelegramMessage
from tests.test_ingest import env  # noqa: F401 - pytest fixture


@pytest.mark.parametrize("value", [
    "@Arbitrary_Source", "t.me/s/arbitrary_source", "https://arbitrary_source.t.me",
    "https://t.me/arbitrary_source/12/34",
])
def test_student_telegram_source_normalizes_public_links(value):
    assert StudentSource(platform="telegram", username=value).username == "arbitrary_source"


@pytest.mark.parametrize("value", [
    "https://t.me/+PrivateInvite", "https://t.me/c/12345/1", "https://t.me/joinchat/invite",
    "https://evil.example/t.me/fake", "123456789",
])
def test_student_telegram_source_rejects_private_or_unrelated_links(value):
    with pytest.raises(ValidationError):
        StudentSource(platform="telegram", username=value)


class FakeTelegram:
    def __init__(self):
        now = datetime.now(timezone.utc)
        self.messages = {
            "unspecified_jobs": [
                SimpleNamespace(id=12, date=now, message="Вакансия Junior Backend", entities=[]),
                SimpleNamespace(id=11, date=now, message=None),
            ],
            "unspecified_group": [
                SimpleNamespace(
                    id=23, date=now, message="🚀 Приглашаем на митап по Backend. Регистрация открыта.",
                    entities=[types.MessageEntityTextUrl(3, 10, "https://example.org/signup")],
                ),
                SimpleNamespace(id=22, date=now, message="Просто разговор", entities=[]),
            ],
        }
        self.requests = []

    async def __call__(self, request):
        assert isinstance(request, functions.contacts.ResolveUsernameRequest)
        self.requests.append(request.username)
        if request.username == "personal_profile":
            return types.contacts.ResolvedPeer(peer=types.PeerUser(7), chats=[], users=[])

        is_group = request.username == "unspecified_group"
        chat = types.Channel(
            id=3 if is_group else 4, title="Example", photo=types.ChatPhotoEmpty(),
            date=datetime.now(timezone.utc), megagroup=is_group, broadcast=not is_group,
            username=request.username if not is_group else None, access_hash=123,
            usernames=[types.Username(request.username, active=True)] if is_group else [],
        )
        return types.contacts.ResolvedPeer(peer=types.PeerChannel(chat.id), chats=[chat], users=[])

    async def iter_messages(self, chat, *, limit):
        assert limit == 360
        username = chat.username or chat.usernames[0].username
        for message in self.messages[username]:
            yield message


@pytest.mark.asyncio
async def test_student_collects_event_and_vacancy_from_unlisted_group_and_channel(env, monkeypatch):
    client, headers = env["client"], env["student"]
    fake = FakeTelegram()
    history = TelegramHistory()
    monkeypatch.setattr(history, "connected_client", AsyncMock(return_value=fake))
    monkeypatch.setattr(student_sources, "telegram_history", history)
    monkeypatch.setattr(settings, "TELEGRAM_USE_BOT", True)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_CHANNELS", "unrelated_channel")
    monkeypatch.setattr(settings, "TELEGRAM_SESSION", SecretStr("mock-session"))
    no_preview = AsyncMock(side_effect=AssertionError("HTML preview used"))
    monkeypatch.setattr(student_sources, "fetch_channel_messages", no_preview)
    monkeypatch.setattr(student_sources, "read_channel_messages", no_preview)

    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    assert (await client.put(
        "/api/v1/profile/student", headers=headers, json={"course": 3, "interest_ids": [topic]},
    )).is_success

    daily = "/api/v1/student/daily"
    response = await client.post(daily, headers=headers, json={"sources": [
        {"platform": "telegram", "username": "https://t.me/unspecified_group/23"},
        {"platform": "telegram", "username": "@unspecified_jobs"},
        {"platform": "telegram", "username": "@personal_profile"},
    ]})
    assert response.status_code == 202
    result = (await client.get(daily, headers=headers)).json()
    assert result["status"] == "ready"
    assert [row["status"] for row in result["report"]] == ["ok", "ok", "error"]
    assert set(fake.requests) == {"unspecified_group", "unspecified_jobs", "personal_profile"}
    cards = {item["type"]: item for item in result["items"]}
    assert cards["event"]["source_url"] == "https://t.me/unspecified_group/23"
    assert cards["event"]["action_url"] == "https://example.org/signup"
    assert cards["junior_job"]["source_url"] == "https://t.me/unspecified_jobs/12"
    no_preview.assert_not_called()


@pytest.mark.asyncio
async def test_history_respects_telegram_flood_wait(monkeypatch):
    class RateLimited:
        async def __call__(self, request):
            raise errors.FloodWaitError(request, capture=60)

    history = TelegramHistory()
    connect = AsyncMock(return_value=RateLimited())
    monkeypatch.setattr(history, "connected_client", connect)
    for username in ("first_group", "second_group"):
        with pytest.raises(TelegramFetchError, match="ограничил частоту"):
            await history.read(username, limit=120)
    connect.assert_awaited_once()


@pytest.mark.asyncio
async def test_public_preview_is_used_after_history_transport_failure(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_SESSION", SecretStr("mock-session"))
    history = AsyncMock(side_effect=TelegramHistoryTemporarilyUnavailable("timeout"))
    monkeypatch.setattr(student_sources.telegram_history, "read", history)
    preview = AsyncMock(return_value=[TelegramMessage("arbitrary_source", 7, "Вакансия Backend")])
    monkeypatch.setattr(student_sources, "fetch_channel_messages", preview)
    (record,) = await read_telegram("arbitrary_source")
    assert record.external_id == "arbitrary_source:7"
    preview.assert_awaited_once_with("arbitrary_source", limit=120, page_limit=3)

    history.side_effect = TelegramFetchError("История недоступна")
    with pytest.raises(SourceUnavailable, match="История недоступна"):
        await read_telegram("arbitrary_source")
    assert preview.await_count == 1


@pytest.mark.asyncio
async def test_bot_mode_does_not_limit_custom_sources_to_bot_channels(monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_USE_BOT", True)
    monkeypatch.setattr(student_sources, "read_channel_messages", AsyncMock(return_value=[]))
    preview = AsyncMock(return_value=[TelegramMessage("arbitrary_source", 7, "Вакансия Backend")])
    monkeypatch.setattr(student_sources, "fetch_channel_messages", preview)
    (record,) = await read_telegram("arbitrary_source")
    assert record.external_id == "arbitrary_source:7"
