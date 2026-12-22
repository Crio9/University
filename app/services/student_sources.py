"""Read recent text publications from supported public student sources."""

import asyncio
import re
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from app.services.telegram_source import TelegramFetchError, clean_channel, fetch_channel_messages

POST_LIMIT = 60


class SourceUnavailable(Exception):
    pass


class StudentSource(BaseModel):
    platform: Literal["telegram"]
    username: str = Field(max_length=100)
    title: str | None = Field(default=None, max_length=160)

    @field_validator("username")
    @classmethod
    def clean_input(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def normalize(self):
        value = self.username
        if re.match(r"(?:t\.me|telegram\.me)/", value, re.I):
            value = "https://" + value
        if "://" in value:
            url = urlsplit(value)
            if url.scheme != "https" or url.netloc.lower() not in {"t.me", "telegram.me"} or url.query or url.fragment:
                raise ValueError("Укажите username или публичную ссылку на источник")
            value = url.path.strip("/")
        self.username = clean_channel(value.removeprefix("s/"))
        return self


async def read_student_source(source: StudentSource):
    from app.core.config import settings
    from app.services import telegram_reader

    preview_budget = 30
    if settings.TELEGRAM_SESSION:
        try:
            async with asyncio.timeout(10):
                return await telegram_reader.history(settings, source.username, POST_LIMIT)
        except TimeoutError:
            # Leave time for the public preview. Never bypass explicit reader restrictions.
            preview_budget = 8
        except telegram_reader.ReaderError as exc:
            raise SourceUnavailable(str(exc)) from exc
    try:
        posts = await fetch_channel_messages(source.username, limit=POST_LIMIT, page_limit=4, time_budget=preview_budget)
        return list(reversed(posts))
    except TelegramFetchError as exc:
        raise SourceUnavailable(
            "Telegram не даёт публичную ленту этого источника. "
            "Проверьте ссылку и настройку Telethon."
        ) from exc
