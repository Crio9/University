"""Run one Telegram Bot API polling worker for this deployment."""

import asyncio
import logging
import re
import signal

import httpx

from app.core.config import settings
from app.db.database import AsyncSessionLocal, engine
from app.services.telegram_bot import POLL_TIMEOUT, poll_bot
from app.services.telegram_source import clean_channel


async def run(token, channels, forwarders):
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(POLL_TIMEOUT + 10, connect=10)) as client:
            await poll_bot(client, token, channels, forwarders, AsyncSessionLocal)
    except asyncio.CancelledError:
        pass
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        await engine.dispose()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    token = settings.TELEGRAM_BOT_TOKEN.get_secret_value().strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise SystemExit("Set a valid TELEGRAM_BOT_TOKEN.")
    try:
        channels = {clean_channel(value) for value in settings.TELEGRAM_BOT_CHANNELS.split(",") if value.strip()}
        forwarders = {int(value) for value in settings.TELEGRAM_BOT_FORWARDERS.split(",") if value.strip()}
    except ValueError:
        raise SystemExit("Use comma-separated channel usernames and Telegram user IDs.") from None
    if not channels or any(user_id <= 0 for user_id in forwarders):
        raise SystemExit("Set TELEGRAM_BOT_CHANNELS and use positive IDs in TELEGRAM_BOT_FORWARDERS.")
    asyncio.run(run(token, channels, forwarders))


if __name__ == "__main__":
    main()
