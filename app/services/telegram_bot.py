"""Receive public channel posts and authorized forwards via the Telegram Bot API."""

import asyncio
import logging
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.telegram_bot_source import BotPost, store_bot_posts
from app.services.telegram_source import TelegramMessage, clean_channel

logger = logging.getLogger(__name__)
POLL_TIMEOUT = 30
UPDATE_TYPES = ("channel_post", "edited_channel_post", "message")


class TelegramPollError(Exception):
    def __init__(self, reason: str, retry_after: int = 0):
        super().__init__(reason)
        self.retry_after = retry_after


def message_links(text: str, entities: list[dict]) -> tuple[str, ...]:
    # Telegram counts offsets and lengths in UTF-16 code units.
    encoded = text.encode("utf-16-le")
    links = []
    for entity in entities:
        try:
            if entity["type"] == "text_link":
                link = entity["url"]
            elif entity["type"] == "url":
                start, length = entity["offset"], entity["length"]
                if start < 0 or length <= 0 or 2 * (start + length) > len(encoded):
                    continue
                link = encoded[2 * start : 2 * (start + length)].decode("utf-16-le")
                if "://" not in link and not link.startswith(("/", "mailto:")):
                    link = "https://" + link
            else:
                continue
            url = urlsplit(link)
            if url.scheme in ("http", "https") and url.hostname and not url.username and len(link) <= 2048:
                links.append(link)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return tuple(dict.fromkeys(links))[:30]


def parse_bot_post(
    update: dict, channels: set[str], forwarders: set[int],
) -> BotPost | None:
    """Return the source message identity and snapshot revision, if allowed."""
    try:
        post = update.get("edited_channel_post", update.get("channel_post"))
        if post is None:
            post = update["message"]
            if post["chat"]["type"] != "private" or post["from"]["id"] not in forwarders:
                return None
            origin = post["forward_origin"]
            if origin["type"] != "channel":
                return None
            channel, message_id, date = origin["chat"], origin["message_id"], origin["date"]
            revision, update_id = date, 0
        else:
            channel, message_id, date = post["chat"], post["message_id"], post["date"]
            revision, update_id = post.get("edit_date", date), update["update_id"]

        if channel["type"] != "channel" or type(message_id) is not int or message_id <= 0:
            return None
        username = clean_channel(channel["username"])
        if username not in channels:
            return None
        text = post.get("text", post.get("caption", ""))
        entities = post.get("entities" if "text" in post else "caption_entities", [])
        if not text.strip() or type(revision) is not int:
            return None
        published_at = datetime.fromtimestamp(date, timezone.utc)
        message = TelegramMessage(username, message_id, text.strip(), published_at, message_links(text, entities))
        return BotPost(message, revision, update_id)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        return None


async def get_updates(client: httpx.AsyncClient, token: str, offset: int | None) -> list[dict]:
    payload = {"timeout": POLL_TIMEOUT, "allowed_updates": UPDATE_TYPES}
    if offset is not None:
        payload["offset"] = offset
    try:
        response = await client.post(f"https://api.telegram.org/bot{token}/getUpdates", json=payload)
    except httpx.RequestError as exc:
        # The request URL contains the token, so never log the original exception.
        raise TelegramPollError(type(exc).__name__) from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.is_success and isinstance(data, dict) and data.get("ok") is True:
        updates = data.get("result")
        if isinstance(updates, list) and all(
            isinstance(update, dict) and type(update.get("update_id")) is int for update in updates
        ):
            return updates
        raise TelegramPollError("unexpected getUpdates response")
    parameters = data.get("parameters") if isinstance(data, dict) else None
    retry_after = parameters.get("retry_after", 0) if isinstance(parameters, dict) else 0
    raise TelegramPollError(
        f"Bot API HTTP {response.status_code}", retry_after if type(retry_after) is int else 0,
    )


async def poll_bot(
    client: httpx.AsyncClient, token: str, channels: set[str], forwarders: set[int],
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    offset = None
    delay = 1
    healthy = False
    while True:
        try:
            updates = await get_updates(client, token, offset)
            posts = [
                result for update in updates
                if (result := parse_bot_post(update, channels, forwarders)) is not None
            ]
            if posts:
                async with sessions.begin() as db:
                    await store_bot_posts(db, posts)
            # Telegram confirms a batch on the next request with a higher offset.
            # A restart may replay a batch; the DB upsert makes that safe.
            offset = max(update["update_id"] for update in updates) + 1 if updates else None
            if not healthy:
                logger.info("Telegram polling is active")
            if posts:
                logger.info("Committed %d Telegram post snapshots", len(posts))
            delay = 1
            healthy = True
        except (TelegramPollError, SQLAlchemyError, OSError) as exc:
            retry_after = exc.retry_after if isinstance(exc, TelegramPollError) else 0
            reason = str(exc) if isinstance(exc, TelegramPollError) else type(exc).__name__
            wait = max(delay, retry_after)
            logger.warning("Telegram polling failed (%s); retrying in %d s", reason, wait)
            healthy = False
            offset = None
            await asyncio.sleep(wait)
            delay = min(delay * 2, 60)
