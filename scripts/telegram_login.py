"""Interactive login runs only on the developer's machine."""
import asyncio
from pathlib import Path

from dotenv import dotenv_values, set_key
from telethon import TelegramClient
from telethon.sessions import StringSession


async def login():
    path = Path(".env")
    env = dotenv_values(path)
    if not (env.get("TELEGRAM_API_ID") or "").isdigit() or not env.get("TELEGRAM_API_HASH"):
        raise SystemExit("Заполни TELEGRAM_API_ID и TELEGRAM_API_HASH в .env")
    client = TelegramClient(StringSession(), int(env["TELEGRAM_API_ID"]), env["TELEGRAM_API_HASH"])
    async with client:
        if await client.is_bot():
            raise SystemExit("Нужен аккаунт пользователя Telegram.")
        path.chmod(0o600)
        set_key(str(path), "TELEGRAM_SESSION", client.session.save())
        print("Сессия сохранена локально. Перезапусти сервер.")


if __name__ == "__main__":
    asyncio.run(login())
