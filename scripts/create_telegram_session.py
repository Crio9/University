"""Authorize a Telegram reader account and save its session to a local secret file."""

import asyncio
import os
from getpass import getpass
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

from app.core.config import settings

OUTPUT = Path(".local/telegram-session.env")


async def authorize() -> str:
    client = TelegramClient(
        StringSession(), settings.TELEGRAM_API_ID, settings.TELEGRAM_API_HASH.get_secret_value(),
        receive_updates=False,
    )
    try:
        # Passing a phone number explicitly keeps bot tokens out of this flow.
        phone = input("Номер служебного аккаунта с кодом страны: ").strip()
        if not phone.startswith("+") or not phone[1:].isascii() or not phone[1:].isdigit():
            raise SystemExit("Укажите телефон в международном формате.")
        await client.start(
            phone=phone, code_callback=lambda: getpass("Код Telegram: "),
            password=lambda: getpass("Пароль двухэтапной проверки Telegram: "),
        )
        return client.session.save()
    finally:
        await client.disconnect()


def main() -> None:
    if not settings.TELEGRAM_API_ID or not settings.TELEGRAM_API_HASH:
        raise SystemExit("Задайте TELEGRAM_API_ID и TELEGRAM_API_HASH в окружении.")
    if OUTPUT.exists():
        raise SystemExit(f"Файл {OUTPUT} уже существует. Перенесите его перед выпуском новой сессии.")

    session = asyncio.run(authorize())
    OUTPUT.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(OUTPUT, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(f"TELEGRAM_SESSION={session}\n")
    print(f"Сессия сохранена в {OUTPUT}.")


if __name__ == "__main__":
    main()
