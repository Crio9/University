"""Read public channels only, without joining or exposing the reader's dialogs."""

import asyncio
from contextlib import asynccontextmanager
from struct import error as StructError

from telethon import TelegramClient, errors, functions, types
from telethon.sessions import StringSession

from app.services.shared_reads import current
from app.services.telegram_source import TelegramMessage


def to_message(username: str, post: types.Message) -> TelegramMessage | None:
    text = (post.raw_text or "").strip()
    if not text:
        return None

    links: dict[str, None] = {}
    for entity, label in post.get_entities_text():
        if isinstance(entity, types.MessageEntityTextUrl):
            url = entity.url
        elif isinstance(entity, types.MessageEntityUrl):
            url = label
        else:
            continue
        if url.startswith(("https://", "http://")):
            links[url] = None

    return TelegramMessage(username, post.id, text, post.date, tuple(links))


class ReaderError(Exception):
    pass


def public(chat):
    return isinstance(chat, types.Channel) and chat.username and (chat.broadcast or chat.megagroup)


@asynccontextmanager
async def reader(settings):
    async with current().telegram:
        remaining = current().telegram_until - asyncio.get_running_loop().time()
        if remaining > 0:
            raise ReaderError(f"Telegram ограничил запросы. Повтори через {int(remaining) + 1} с.")
        async with connection(settings) as client:
            yield client


@asynccontextmanager
async def connection(settings):
    client = None
    try:
        if not (settings.TELEGRAM_SESSION and settings.TELEGRAM_API_HASH and settings.TELEGRAM_API_ID):
            raise ReaderError("Для поиска настрой Telegram в .env и запусти scripts.telegram_login.")
        client = TelegramClient(
            StringSession(settings.TELEGRAM_SESSION), int(settings.TELEGRAM_API_ID),
            settings.TELEGRAM_API_HASH, receive_updates=False, flood_sleep_threshold=0,
            request_retries=1, connection_retries=1, raise_last_call_error=True,
        )
        await client.connect()
        if not await client.is_user_authorized():
            raise ReaderError("Сессия Telegram истекла. Повтори вход через scripts.telegram_login.")
        yield client
    except errors.FloodWaitError as exc:
        current().telegram_until = max(current().telegram_until, asyncio.get_running_loop().time() + exc.seconds)
        raise ReaderError(f"Telegram ограничил запросы. Повтори через {exc.seconds} с.") from None
    except (errors.UsernameInvalidError, errors.UsernameNotOccupiedError, errors.ChannelPrivateError):
        raise ReaderError("Публичный канал или группа не найдены.") from None
    except (errors.RPCError, OSError, ValueError, RuntimeError, StructError):
        raise ReaderError("Не удалось прочитать Telegram. Проверь доступ к источнику и сессию.") from None
    finally:
        if client is not None:
            await client.disconnect()


async def search(settings, query, username, exact):
    return await current().once(("search", query.lower()), lambda: _search(settings, query, username, exact))


async def _search(settings, query, username, exact):
    async with asyncio.timeout(15), reader(settings) as client:
        chats = []
        if username:
            try:
                chats.append(await client.get_entity("@" + username))
            except (ValueError, errors.UsernameInvalidError, errors.UsernameNotOccupiedError):
                pass
        if not exact:
            result = await client(functions.contacts.SearchRequest(q=query, limit=12))
            ids = {p.channel_id for p in result.results if isinstance(p, types.PeerChannel)}
            chats.extend(c for c in result.chats if c.id in ids)
        return list({c.id: {
            "username": c.username.lower(), "title": c.title,
            "kind": "Группа" if c.megagroup else "Канал",
        } for c in chats if public(c)}.values())[:10]


async def history(settings, username, limit):
    async with asyncio.timeout(34), reader(settings) as client:
        chat = await client.get_entity("@" + username)
        if not public(chat):
            raise ReaderError("Укажи публичный канал или группу Telegram.")
        posts = []
        async for post in client.iter_messages(chat, limit=limit * 3):
            if isinstance(post, types.Message) and (item := to_message(username, post)):
                posts.append(item)
                if len(posts) == limit:
                    break
        if not posts:
            raise ReaderError("В последних сообщениях нет доступного текста.")
        return posts
