"""Store bot snapshots independently of editor-managed raw content."""

from dataclasses import dataclass
from datetime import timezone

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import AsyncSessionLocal
from app.models import TelegramChannelPost
from app.services.telegram_source import (
    MAX_SYNC_LIMIT, TelegramFetchError, TelegramMessage, clean_channel, fetch_channel_messages,
)


@dataclass(frozen=True)
class BotPost:
    message: TelegramMessage
    revision: int
    update_id: int


async def store_bot_posts(db: AsyncSession, posts: list[BotPost]) -> None:
    rows = {}
    for post in posts:
        message = post.message
        key = (message.channel, message.message_id)
        if key in rows and (rows[key]["revision"], rows[key]["update_id"]) >= (post.revision, post.update_id):
            continue
        rows[key] = dict(
            channel=message.channel, message_id=message.message_id, text=message.text,
            published_at=message.published_at, revision=post.revision,
            update_id=post.update_id, links=list(message.links),
        )
    if not rows:
        return
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(TelegramChannelPost).values([rows[key] for key in sorted(rows)])
    incoming = statement.excluded
    await db.execute(statement.on_conflict_do_update(
        index_elements=[TelegramChannelPost.channel, TelegramChannelPost.message_id],
        set_={
            "text": incoming.text, "revision": incoming.revision,
            "update_id": incoming.update_id, "links": incoming.links,
        },
        where=tuple_(TelegramChannelPost.revision, TelegramChannelPost.update_id)
        < tuple_(incoming.revision, incoming.update_id),
    ))


async def read_channel_messages(
    channel: str, limit: int = 20, *, page_limit: int | None = None,
) -> list[TelegramMessage]:
    if not settings.TELEGRAM_USE_BOT:
        kwargs = {"page_limit": page_limit} if page_limit is not None else {}
        return await fetch_channel_messages(channel, limit, **kwargs)

    username = clean_channel(channel)
    if not 1 <= limit <= MAX_SYNC_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_SYNC_LIMIT}")
    try:
        async with AsyncSessionLocal() as db:
            rows = list(await db.scalars(
                select(TelegramChannelPost).where(TelegramChannelPost.channel == username)
                .order_by(TelegramChannelPost.message_id.desc()).limit(limit)
            ))
    except (SQLAlchemyError, OSError):
        raise TelegramFetchError("Хранилище постов Telegram временно недоступно.") from None
    return [
        TelegramMessage(
            row.channel, row.message_id, row.text,
            row.published_at.replace(tzinfo=timezone.utc) if row.published_at.tzinfo is None else row.published_at,
            tuple(row.links),
        )
        for row in reversed(rows)
    ]
