"""Читает недавние текстовые сообщения публичного канала или группы Telegram."""

import argparse
import asyncio
import os
from pathlib import Path
from struct import error as StructError

from dotenv import load_dotenv
from pydantic import ValidationError
from telethon import TelegramClient, errors, types
from telethon.sessions import StringSession

from app.services.student_sources import StudentSource
from app.services.telegram_reader import to_message


ROOT = Path(__file__).resolve().parents[1]


async def print_history(client: TelegramClient, username: str, limit: int) -> None:
    chat = await client.get_entity(f"@{username}")
    if not isinstance(chat, types.Channel) or not (chat.broadcast or chat.megagroup):
        raise ValueError("Укажите публичный канал или супергруппу Telegram.")

    kind = "групповой чат" if chat.megagroup else "канал"
    print(f"@{username} · {kind}")
    # Scan past service messages and media without captions, within a bounded history window.
    received = 0
    async for post in client.iter_messages(chat, limit=limit * 3):
        if not isinstance(post, types.Message) or (message := to_message(username, post)) is None:
            continue
        print(f"{message.published_at} · {message.source_url} · {message.text!r}")
        for link in message.links:
            print(f"  {link!r}")
        received += 1
        if received == limit:
            break
    print(f"Текстовых сообщений: {received}")


async def inspect_history(username: str, limit: int) -> None:
    load_dotenv(ROOT / ".env")
    api_id = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    if not api_id.isdecimal() or int(api_id) == 0 or not api_hash:
        raise ValueError("Задайте TELEGRAM_API_ID и TELEGRAM_API_HASH в окружении или в .env.")

    session_string = os.getenv("TELEGRAM_SESSION", "").strip()
    if session_string:
        try:
            session = StringSession(session_string)
        except (ValueError, StructError):
            raise ValueError("TELEGRAM_SESSION должна содержать строку Telethon StringSession.") from None
    else:
        directory = ROOT / ".local" / "telegram-inspection"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        session = str(directory / "reader.session")

    async with TelegramClient(
        session, int(api_id), api_hash, receive_updates=False, flood_sleep_threshold=0,
        connection_retries=2, request_retries=2, raise_last_call_error=True,
    ) as client:
        if await client.is_bot():
            raise ValueError("Для чтения истории войдите через пользовательскую сессию.")
        await print_history(client, username, limit)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="Публичный @username или ссылка t.me")
    parser.add_argument("--limit", type=int, default=10, metavar="N", help="От 1 до 60 текстовых сообщений")
    args = parser.parse_args()
    if not 1 <= args.limit <= 60:
        parser.error("--limit должен быть от 1 до 60")
    try:
        source = StudentSource(platform="telegram", username=args.source)
    except ValidationError:
        parser.error("Укажите публичный @username или ссылку t.me на канал или группу")

    try:
        asyncio.run(inspect_history(source.username, args.limit))
    except (errors.UsernameNotOccupiedError, errors.UsernameInvalidError):
        parser.exit(1, "Telegram не нашёл источник с таким username.\n")
    except errors.ChannelPrivateError:
        parser.exit(1, "История недоступна для этого аккаунта Telegram.\n")
    except errors.FloodWaitError as exc:
        parser.exit(1, f"Telegram ограничил запросы. Повторите через {exc.seconds} с.\n")
    except errors.ApiIdInvalidError:
        parser.exit(1, "Telegram отклонил API ID или API hash. Проверьте значения в .env.\n")
    except errors.UnauthorizedError:
        parser.exit(1, "Telegram отклонил пользовательскую сессию. Потребуется новый вход.\n")
    except (TimeoutError, OSError):
        parser.exit(1, "Не удалось завершить запрос к Telegram. Проверьте подключение и повторите запуск.\n")
    except errors.RPCError as exc:
        parser.exit(1, f"Telegram вернул ошибку {type(exc).__name__}.\n")
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Чтение отменено.\n")


if __name__ == "__main__":
    main()
