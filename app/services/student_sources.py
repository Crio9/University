"""Read recent text publications from supported public student sources."""

import json
import re
from datetime import datetime, time, timedelta, timezone
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, field_validator, model_validator

from app.core.config import settings
from app.schemas.raw_content import RawContentCreate
from app.services.publication import MOSCOW
from app.services.student_opportunities import source_candidate
from app.services.telegram_source import TelegramFetchError, TelegramMessage, clean_channel, fetch_channel_messages

LIMIT = 25
RKSI_URL = "https://rksi.ru/umirhack2026"
VK_USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{1,63}\Z")


class SourceUnavailable(Exception):
    pass


class StudentSource(BaseModel):
    platform: Literal["telegram", "vk", "website"]
    username: str

    @field_validator("username")
    @classmethod
    def clean_input(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def normalize(self):
        if self.platform == "website":
            if self.username.rstrip("/") != RKSI_URL:
                raise ValueError("Для веб-источника поддерживается страница UMIRHack на сайте РКСИ")
            self.username = RKSI_URL
            return self

        value = self.username
        if "://" in value:
            url = urlsplit(value)
            hosts = {"t.me", "telegram.me"} if self.platform == "telegram" else {"vk.com", "vk.ru"}
            if url.scheme != "https" or url.netloc.lower() not in hosts or url.query or url.fragment:
                raise ValueError("Укажите username или публичную ссылку на источник")
            value = url.path.strip("/")
        if self.platform == "telegram":
            self.username = clean_channel(value.removeprefix("s/"))
        else:
            self.username = value.removeprefix("@").lower()
            if not VK_USERNAME.fullmatch(self.username):
                raise ValueError("Укажите короткое имя сообщества VK")
        return self


def telegram_record(message: TelegramMessage):
    return RawContentCreate(
        source_type="telegram", external_id=message.external_id,
        raw_text=message.text[:20000], source_url=message.source_url,
        source_published_at=message.published_at,
        ingest_metadata={"channel": message.channel, "message_id": message.message_id,
                         "links": list(message.links)},
    )


def telegram_export(username: str, contents: str):
    try:
        payload = json.loads(contents.lstrip("\ufeff"))
    except (ValueError, RecursionError) as exc:
        raise SourceUnavailable("Откройте экспорт Telegram Desktop в формате JSON") from exc
    messages = payload.get("messages") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        raise SourceUnavailable("Экспортируйте один чат через меню «Экспорт истории чата»")
    parsed = []
    for item in messages:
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
        links = tuple(dict.fromkeys(entity["href"]
                                   for entity in [*inline_entities, *(entities if isinstance(entities, list) else [])]
                                   if isinstance(entity, dict) and isinstance(entity.get("href"), str)))
        parsed.append(TelegramMessage(username, post_id, value, stamp, links))
    return sorted(parsed, key=lambda message: message.message_id, reverse=True)[:120]


async def read_telegram(username, export_text=None):
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=14)
    misses = 0

    def stop_after_page(page):
        nonlocal misses
        if all(post.published_at and post.published_at < cutoff for post in page):
            return True
        if any(source_candidate(telegram_record(post), now) for post in page):
            misses = 0
        else:
            misses += 1
        return misses >= 2

    if export_text is not None:
        messages = telegram_export(username, export_text)
        kept = []
        for offset in range(0, len(messages), 20):
            page = messages[offset:offset + 20]
            kept.extend(page)
            if stop_after_page(page):
                break
        messages = kept
    else:
        try:
            messages = await fetch_channel_messages(
                username, limit=120, stop_after_page=stop_after_page, page_limit=6,
            )
        except TelegramFetchError as exc:
            raise SourceUnavailable("Telegram не даёт публичную ленту этого источника. "
                                    "Загрузите JSON из Telegram Desktop или выберите публичный канал.") from exc
    return [telegram_record(message) for message in messages]


def vk_records(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        error = payload.get("error") if isinstance(payload, dict) else None
        code = error.get("error_code") if isinstance(error, dict) else None
        if code == 5:
            raise SourceUnavailable("VK отклонил токен (код 5). Проверьте VK_ACCESS_TOKEN.")
        if code in (7, 15, 27):
            raise SourceUnavailable(f"VK запретил чтение стены (код {code}). Проверьте тип токена и доступ к сообществу.")
        if code in (6, 29):
            raise SourceUnavailable(f"VK ограничил частоту запросов (код {code}). Повторите сбор позже.")
        raise SourceUnavailable("VK не предоставил доступ к стене сообщества")
    items = payload["response"].get("items")
    if not isinstance(items, list):
        raise SourceUnavailable("VK вернул неизвестный формат стены")
    records = []
    for item in items:
        if not isinstance(item, dict):
            continue
        owner, post, timestamp = (item.get(key) for key in ("owner_id", "id", "date"))
        contents = item.get("text")
        if not (isinstance(owner, int) and owner < 0 and isinstance(post, int)
                and isinstance(timestamp, int) and isinstance(contents, str) and contents.strip()):
            continue
        links = [str(attachment["link"]["url"]) for attachment in item.get("attachments", [])
                 if attachment.get("type") == "link" and attachment.get("link", {}).get("url")]
        records.append(RawContentCreate(
            source_type="vk", external_id=f"{owner}_{post}", raw_text=contents[:20000],
            source_url=f"https://vk.com/wall{owner}_{post}",
            source_published_at=datetime.fromtimestamp(timestamp, timezone.utc),
            ingest_metadata={"links": links},
        ))
    if items and not records and all(isinstance(item, dict) and item.get("owner_id", 0) > 0 for item in items):
        raise SourceUnavailable("Укажите сообщество VK")
    return records


async def read_vk(username):
    if not settings.VK_ACCESS_TOKEN:
        raise SourceUnavailable("Для чтения стены VK настройте VK_ACCESS_TOKEN")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post("https://api.vk.com/method/wall.get", data={
                "domain": username, "count": LIMIT, "filter": "owner",
                "v": "5.199", "access_token": settings.VK_ACCESS_TOKEN,
            })
            response.raise_for_status()
            return vk_records(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        raise SourceUnavailable("Не удалось прочитать стену VK") from exc


async def read_rksi():
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(RKSI_URL)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SourceUnavailable("Страница РКСИ недоступна") from exc
    page = BeautifulSoup(response.text, "html.parser")
    heading = page.find("h1", string=re.compile("UMIRHack 2026"))
    if heading is None:
        raise SourceUnavailable("На странице РКСИ не найдено объявление")
    body = heading.parent
    contents = body.get_text(" ", strip=True)
    date_range = re.search(r"\b(\d{1,2})\s*[–-]\s*(\d{1,2})\s+апреля\b", contents, re.I)
    if date_range is None or not 1 <= int(date_range[2]) <= 30:
        raise SourceUnavailable("На странице РКСИ не найден срок проведения")
    ends_at = datetime.combine(datetime(2026, 4, int(date_range[2])).date(), time.max, MOSCOW)
    return [RawContentCreate(
        source_type="website", external_id="rksi:umirhack2026", raw_text=contents[:20000],
        source_url=RKSI_URL, ingest_metadata={
            "ends_at": ends_at.isoformat(),
            "links": [urljoin(RKSI_URL, link["href"]) for link in body.select("a[href]")],
        },
    )]


async def read_student_source(source: StudentSource, export_text: str | None = None):
    if source.platform == "telegram":
        return await read_telegram(source.username, export_text)
    if source.platform == "vk":
        raise SourceUnavailable("Чтение VK пока отложено. Выберите Telegram.")
    return await read_rksi()
