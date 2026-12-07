"""Read recent text publications from supported public student sources."""

import asyncio
import re
from datetime import datetime, time, timezone
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, field_validator, model_validator

from app.core.config import settings
from app.schemas.raw_content import RawContentCreate
from app.services.publication import MOSCOW
from app.services.telegram_source import TelegramFetchError, TelegramMessage, clean_channel, fetch_channel_messages

LIMIT = 25
RKSI_URL = "https://rksi.ru/umirhack2026"
VK_USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{1,63}\Z")
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"]+")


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


def text_links(text):
    return [match.rstrip(".,;:!?)]}") for match in URL_IN_TEXT.findall(text)]


def telegram_record(message: TelegramMessage):
    return RawContentCreate(
        source_type="telegram", external_id=message.external_id,
        raw_text=message.text[:20000], source_url=message.source_url,
        source_published_at=message.published_at,
        ingest_metadata={"channel": message.channel, "message_id": message.message_id,
                         "links": list(message.links)},
    )


async def read_telegram_group(username):
    from telethon import TelegramClient
    from telethon.errors import RPCError
    from telethon.sessions import StringSession
    from telethon.tl.types import Channel, MessageEntityTextUrl

    try:
        async with asyncio.timeout(20):
            client = TelegramClient(
                StringSession(settings.TELEGRAM_SESSION), settings.TELEGRAM_API_ID,
                settings.TELEGRAM_API_HASH, receive_updates=False, flood_sleep_threshold=0,
            )
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise SourceUnavailable("Сессия Telegram не авторизована")
                channel = await client.get_entity("@" + username)
                if not isinstance(channel, Channel) or not channel.username:
                    raise SourceUnavailable("Источник не является публичным каналом или группой")
                messages = []
                async for message in client.iter_messages(channel, limit=LIMIT):
                    if not message.raw_text:
                        continue
                    links = [entity.url for entity in message.entities or [] if isinstance(entity, MessageEntityTextUrl)]
                    messages.append(TelegramMessage(username, message.id, message.raw_text, message.date, tuple(links)))
                return messages
            finally:
                await client.disconnect()
    except (RPCError, OSError, ValueError, TimeoutError) as exc:
        raise SourceUnavailable("Не удалось прочитать публичную историю через Telegram API") from exc


async def read_telegram(username):
    try:
        messages = await fetch_channel_messages(username, limit=LIMIT)
    except TelegramFetchError as exc:
        if not (settings.TELEGRAM_API_ID and settings.TELEGRAM_API_HASH and settings.TELEGRAM_SESSION):
            raise SourceUnavailable("Публичное превью недоступно. Для истории такого чата нужна сессия Telegram.") from exc
        messages = await read_telegram_group(username)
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


async def read_student_source(source: StudentSource):
    if source.platform == "telegram":
        return await read_telegram(source.username)
    if source.platform == "vk":
        return await read_vk(source.username)
    return await read_rksi()
