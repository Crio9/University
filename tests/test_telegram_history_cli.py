from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from telethon import types

from scripts.inspect_telegram_history import print_history, to_message


PUBLISHED = datetime(2026, 12, 17, tzinfo=timezone.utc)


def test_extracts_plain_and_hidden_links_after_emoji():
    plain = "https://example.com"
    label = "Отклик"
    text = f"🙂 {plain} {label}"
    post = types.Message(
        id=42, peer_id=types.PeerChannel(1), date=PUBLISHED, message=text,
        entities=[
            types.MessageEntityUrl(3, len(plain)),
            types.MessageEntityTextUrl(4 + len(plain), len(label), "https://example.org/apply"),
        ],
    )

    message = to_message("public_chat", post)

    assert message.text == text
    assert message.published_at == PUBLISHED
    assert message.external_id == "public_chat:42"
    assert message.source_url == "https://t.me/public_chat/42"
    assert message.links == (plain, "https://example.org/apply")


@pytest.mark.asyncio
@pytest.mark.parametrize("flags", [{"broadcast": True}, {"megagroup": True}])
async def test_channel_and_group_history_skips_empty_and_respects_text_limit(flags, capsys):
    chat = types.Channel(id=1, title="Public", photo=types.ChatPhotoEmpty(), date=PUBLISHED, **flags)

    async def posts():
        yield types.Message(id=43, peer_id=types.PeerChannel(1), message="")
        yield types.Message(id=42, peer_id=types.PeerChannel(1), date=PUBLISHED, message="Текст")
        pytest.fail("The reader must stop once it reaches the requested number of text posts")

    client = Mock(get_entity=AsyncMock(return_value=chat), iter_messages=Mock(return_value=posts()))

    await print_history(client, "public_chat", limit=1)

    client.get_entity.assert_awaited_once_with("@public_chat")
    output = capsys.readouterr().out
    assert "https://t.me/public_chat/42" in output
    assert "https://t.me/public_chat/43" not in output
    assert "Текстовых сообщений: 1" in output
