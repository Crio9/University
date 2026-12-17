"""Read recent text publications from supported public student sources."""

import json
import re
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, field_validator, model_validator

from app.services.telegram_source import TelegramFetchError, TelegramMessage, clean_channel, fetch_channel_messages

TELEGRAM_CHAT_ID = re.compile(r"[a-z_]{1,40}/[1-9][0-9]{0,19}\Z")
POST_LIMIT = 60


class SourceUnavailable(Exception):
    pass


class StudentSource(BaseModel):
    platform: Literal["telegram", "telegram_export"]
    username: str
    title: str | None = None

    @field_validator("username")
    @classmethod
    def clean_input(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def normalize(self):
        if self.platform == "telegram_export":
            if not TELEGRAM_CHAT_ID.fullmatch(self.username):
                raise ValueError("Не удалось определить чат из экспорта Telegram")
            return self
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


def telegram_export_payload(contents: str) -> dict:
    try:
        payload = json.loads(contents.lstrip("\ufeff"))
    except (ValueError, RecursionError) as exc:
        raise SourceUnavailable("Откройте экспорт Telegram Desktop в формате JSON") from exc
    messages = payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        raise SourceUnavailable("Экспортируйте один чат через меню «Экспорт истории чата»")
    return payload


def telegram_export_source(payload: dict) -> StudentSource:
    chat_id, chat_type = payload.get("id"), payload.get("type")
    key = f"{chat_type}/{chat_id}" if type(chat_id) is int and isinstance(chat_type, str) else ""
    if not TELEGRAM_CHAT_ID.fullmatch(key):
        raise SourceUnavailable("В JSON нет ID чата. Экспортируйте один чат через Telegram Desktop.")
    name = payload.get("name")
    title = name.strip()[:160] if isinstance(name, str) else ""
    return StudentSource(platform="telegram_export", username=key, title=title or "История Telegram")


def telegram_export(username: str, contents: str):
    payload = telegram_export_payload(contents)
    parsed = []
    for item in payload["messages"]:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        post_id, value = item.get("id"), item.get("text")
        if type(post_id) is not int or post_id <= 0:
            continue
        inline_entities = value if isinstance(value, list) else []
        if isinstance(value, list):
            value = "".join(entry if isinstance(entry, str) else entry.get("text", "")
                            for entry in value if isinstance(entry, str) or
                            isinstance(entry, dict) and isinstance(entry.get("text"), str))
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            stamp = datetime.fromtimestamp(int(item["date_unixtime"]), timezone.utc)
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        entities = item.get("text_entities")
        links = []
        for entity in [*inline_entities, *(entities if isinstance(entities, list) else [])]:
            if not isinstance(entity, dict):
                continue
            url = entity.get("href") or (entity.get("text") if entity.get("type") == "link" else None)
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                links.append(url)
        links = tuple(dict.fromkeys(links))
        parsed.append(TelegramMessage(username, post_id, value, stamp, links))
    return sorted(parsed, key=lambda message: message.message_id, reverse=True)


async def read_student_source(source: StudentSource, export_text: str | None = None):
    if export_text is not None:
        posts = telegram_export(source.username, export_text)[:POST_LIMIT]
        if not posts:
            raise SourceUnavailable("В экспорте нет читаемых текстовых сообщений.")
        return posts
    if source.platform == "telegram_export":
        raise SourceUnavailable("Загрузите файл истории Telegram повторно.")
    try:
        posts = await fetch_channel_messages(source.username, limit=POST_LIMIT, page_limit=4, time_budget=30)
        return list(reversed(posts))
    except TelegramFetchError as exc:
        raise SourceUnavailable(
            "Telegram не даёт публичную ленту этого источника. "
            "Загрузите JSON из Telegram Desktop или выберите публичный канал."
        ) from exc
