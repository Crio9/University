"""Read recent public channel and supergroup history via Telegram MTProto."""

import asyncio
from struct import error as StructError
from time import monotonic

from telethon import TelegramClient, errors, functions, types
from telethon.sessions import StringSession

from app.core.config import settings
from app.services.telegram_source import (
    MAX_SYNC_LIMIT, TelegramFetchError, TelegramMessage, clean_channel, message_links,
)


class TelegramHistoryTemporarilyUnavailable(TelegramFetchError):
    """The public web preview may still be available after a transport failure."""


def public_chat(resolved: types.contacts.ResolvedPeer, username: str) -> types.Channel:
    if isinstance(resolved.peer, types.PeerChannel):
        for chat in resolved.chats:
            if not isinstance(chat, types.Channel) or chat.id != resolved.peer.channel_id:
                continue
            names = {(chat.username or "").lower()}
            names.update(alias.username.lower() for alias in chat.usernames or [] if alias.active)
            if (chat.broadcast or chat.megagroup) and username in names:
                return chat
    raise TelegramFetchError("Выберите публичную группу или канал Telegram с доступной историей.")


def to_message(username: str, post) -> TelegramMessage | None:
    text = getattr(post, "message", None)
    if not text or not text.strip():
        return None
    entities = []
    for entity in post.entities or []:
        if isinstance(entity, types.MessageEntityUrl):
            entities.append({"type": "url", "offset": entity.offset, "length": entity.length})
        elif isinstance(entity, types.MessageEntityTextUrl):
            entities.append({"type": "text_link", "url": entity.url})
    return TelegramMessage(username, post.id, text.strip(), post.date, message_links(text, entities))


class TelegramHistory:
    def __init__(self):
        self.client: TelegramClient | None = None
        self.connect_lock = asyncio.Lock()
        self.requests = asyncio.Semaphore(2)
        self.paused_until = 0.0

    async def connected_client(self) -> TelegramClient:
        async with self.connect_lock:
            if self.client is None:
                api_hash = settings.TELEGRAM_API_HASH.get_secret_value()
                if not settings.TELEGRAM_API_ID or not api_hash:
                    raise TelegramFetchError("На сервере не настроен доступ к истории Telegram.")
                try:
                    session = StringSession(settings.TELEGRAM_SESSION.get_secret_value().strip())
                except (ValueError, StructError):
                    raise TelegramFetchError("На сервере нужно обновить сессию Telegram.") from None
                if session.auth_key is None:
                    raise TelegramFetchError("На сервере нужно обновить сессию Telegram.")
                self.client = TelegramClient(
                    session, settings.TELEGRAM_API_ID, api_hash,
                    receive_updates=False, timeout=5, connection_retries=1,
                    request_retries=1, retry_delay=1, flood_sleep_threshold=0, raise_last_call_error=True,
                )
            if not self.client.is_connected():
                try:
                    await self.client.connect()
                except (Exception, asyncio.CancelledError):
                    # An interrupted handshake can leave Telethon's transport connected.
                    await self.close()
                    raise
            return self.client

    async def read(self, channel: str, limit: int) -> list[TelegramMessage]:
        username = clean_channel(channel)
        if not 1 <= limit <= MAX_SYNC_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_SYNC_LIMIT}")
        try:
            async with asyncio.timeout(18), self.requests:
                if monotonic() < self.paused_until:
                    raise TelegramFetchError("Telegram ограничил частоту запросов. Повторите сбор позже.")
                try:
                    client = await self.connected_client()
                    resolved = await client(functions.contacts.ResolveUsernameRequest(username=username))
                    chat = public_chat(resolved, username)

                    messages = []
                    # Include text captions and scan past service/media-only entries in busy groups.
                    async for post in client.iter_messages(chat, limit=min(limit * 3, 600)):
                        if (message := to_message(username, post)) is not None:
                            messages.append(message)
                            if len(messages) == limit:
                                break
                    return list(reversed(messages))
                except errors.FloodWaitError as exc:
                    self.paused_until = max(self.paused_until, monotonic() + exc.seconds)
                    raise TelegramFetchError("Telegram ограничил частоту запросов. Повторите сбор позже.") from None
        except (errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
            raise TelegramFetchError(f"Telegram не нашёл публичный источник @{username}.") from None
        except (errors.ChannelPrivateError, errors.ChannelInvalidError, errors.ForbiddenError):
            raise TelegramFetchError("Telegram не дал доступ к истории этого источника.") from None
        except (errors.UnauthorizedError, errors.BotMethodInvalidError, errors.AuthKeyError):
            raise TelegramFetchError("На сервере нужно обновить пользовательскую сессию Telegram.") from None
        except (TimeoutError, OSError, errors.ServerError):
            raise TelegramHistoryTemporarilyUnavailable("Telegram временно не отвечает. Повторите сбор позже.") from None
        except errors.RPCError:
            raise TelegramFetchError("Telegram не смог прочитать историю этого источника.") from None

    async def close(self) -> None:
        client, self.client = self.client, None
        if client is not None:
            await client.disconnect()


telegram_history = TelegramHistory()
