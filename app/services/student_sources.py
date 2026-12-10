"""Read recent text publications from supported public student sources."""

import asyncio
import json
import re
from datetime import datetime, time, timezone
from typing import Literal
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, field_validator, model_validator

from app.core.config import settings
from app.schemas.raw_content import RawContentCreate
from app.services.publication import MONTHS, MOSCOW, source_datetime
from app.services.telegram_bot_source import read_channel_messages
from app.services.telegram_history import TelegramHistoryTemporarilyUnavailable, telegram_history
from app.services.telegram_source import (
    TelegramFetchError, TelegramMessage, clean_channel, fetch_channel_messages,
)

LIMIT = 25
RKSI_URL = "https://rksi.ru/umirhack2026"
HH_ROSTOV_URL = "https://hh.ru/search/vacancy/rss?area=76"
DONDEVCONF_URL = "https://ddconf.ru/dondevconf-code"
STUDENT_WEBSITES = {RKSI_URL, HH_ROSTOV_URL, DONDEVCONF_URL}
HH_RSS_ENDPOINT = "https://hh.ru/search/vacancy/rss"
HH_QUERIES = (
    "backend", "Python OR Java OR PostgreSQL", "frontend OR React OR TypeScript",
    '"аналитик данных" OR "системный аналитик" OR "AI-разработчик"',
    "DevOps OR SRE OR Kubernetes", '"информационная безопасность" OR "кибербезопасность"',
    "стажировка AND (разработчик OR аналитик OR DevOps)",
)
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
            self.username = self.username.rstrip("/")
            if self.username not in STUDENT_WEBSITES:
                raise ValueError("Выберите поддерживаемый сайт из готового набора")
            return self

        value = self.username
        if self.platform == "telegram":
            if re.match(r"(?:(?:[a-z0-9_]+\.)?t\.me|telegram\.me)(?:/|$)", value, re.I):
                value = "https://" + value
            if "://" in value:
                url = urlsplit(value)
                if url.scheme != "https" or url.query or url.fragment:
                    raise ValueError("Укажите публичный @username или ссылку Telegram.")
                path = url.path.strip("/")
                if url.netloc.lower() in {"t.me", "telegram.me"}:
                    parts = path.removeprefix("s/").split("/")
                    if len(parts) > 1 and (
                        parts[0].lower() in {"c", "joinchat"} or len(parts) > 3
                        or not all(re.fullmatch(r"[1-9][0-9]*", part) for part in parts[1:])
                    ):
                        raise ValueError("Укажите публичную ссылку на группу или канал Telegram.")
                    value = parts[0]
                elif url.netloc.lower().endswith(".t.me") and not path:
                    value = url.netloc[:-len(".t.me")]
                else:
                    raise ValueError("Укажите публичную ссылку на группу или канал Telegram.")
            self.username = clean_channel(value.removeprefix("s/"))
        else:
            if "://" in value:
                url = urlsplit(value)
                if url.scheme != "https" or url.netloc.lower() not in {"vk.com", "vk.ru"} or url.query or url.fragment:
                    raise ValueError("Укажите username или публичную ссылку на источник")
                value = url.path.strip("/")
            self.username = value.removeprefix("@").lower()
            if not VK_USERNAME.fullmatch(self.username):
                raise ValueError("Укажите короткое имя сообщества VK")
        return self


DEFAULT_STUDENT_SOURCES = (
    StudentSource(platform="website", username=HH_ROSTOV_URL),
    StudentSource(platform="telegram", username="aston_trainee"),
    StudentSource(platform="website", username=DONDEVCONF_URL),
    StudentSource(platform="telegram", username="rndtechevents"),
    StudentSource(platform="telegram", username="hackrnd"),
    StudentSource(platform="telegram", username="ci_jobs"),
)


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
    return sorted(parsed, key=lambda message: message.message_id, reverse=True)


async def read_live_telegram(username: str) -> list[TelegramMessage]:
    if settings.TELEGRAM_SESSION:
        try:
            return await telegram_history.read(username, limit=120)
        except TelegramHistoryTemporarilyUnavailable as exc:
            try:
                # A short public preview is still useful if MTProto has a transport outage.
                async with asyncio.timeout(12):
                    return await fetch_channel_messages(username, limit=120, page_limit=3)
            except (TimeoutError, TelegramFetchError):
                raise exc from None

    if settings.TELEGRAM_USE_BOT:
        try:
            messages = await read_channel_messages(username, limit=120, page_limit=6)
        except TelegramFetchError:
            messages = []
        if messages:
            return messages
        return await fetch_channel_messages(username, limit=120, page_limit=6)

    return await read_channel_messages(username, limit=120, page_limit=6)


async def read_telegram(username: str, export_text: str | None = None):
    if export_text is not None:
        # The upload size is bounded at the API. Scan the whole supplied file.
        messages = telegram_export(username, export_text)
    else:
        try:
            messages = await read_live_telegram(username)
        except TelegramFetchError as exc:
            if settings.TELEGRAM_SESSION:
                raise SourceUnavailable(str(exc)) from exc
            raise SourceUnavailable("Не удалось прочитать публичную ленту Telegram. "
                                    "Можно загрузить JSON из Telegram Desktop.") from exc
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
    if source.username == HH_ROSTOV_URL:
        return await read_hh_rostov()
    if source.username == DONDEVCONF_URL:
        return await read_dondevconf()
    return await read_rksi()


def hh_rss_records(content):
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as exc:
        raise SourceUnavailable("Не удалось прочитать вакансии из RSS hh.ru") from exc
    if root.tag != "rss" or root.find("channel") is None:
        raise SourceUnavailable("hh.ru не вернул ленту вакансий")

    records = []
    for item in root.findall("channel/item"):
        title = item.findtext("title", "").strip()
        link = re.fullmatch(r"https://(?:rostov\.)?hh\.ru/vacancy/(\d+)", item.findtext("link", ""))
        published = source_datetime(item.findtext("pubDate", ""))
        if not title or not link or not published or not published.tzinfo:
            continue
        description = BeautifulSoup(item.findtext("description", ""), "html.parser").stripped_strings
        fields = dict(field.split(": ", 1) for field in description if ": " in field)
        city = fields.get("Регион")
        if city != "Ростов-на-Дону":
            continue
        company = fields.get("Вакансия компании")
        salary = fields.get("Предполагаемый уровень месячного дохода")
        details = [f"Компания: {company}." if company else "",
                   f"Доход: {salary}." if salary and salary != "не указан" else ""]
        records.append(RawContentCreate(
            source_type="website", external_id=f"hh:{link[1]}", source_url=link[0],
            source_published_at=published,
            raw_text=f"Вакансия\n{title}\n" + "\n".join(filter(None, details)),
            ingest_metadata={"title": title[:255], "city": city, "topic_text": title},
        ))
    return records


async def read_hh_rostov():
    async def search(client, query):
        response = await client.get(HH_RSS_ENDPOINT, params={
            "area": 76, "period": 14, "order_by": "publication_time", "text": query,
        })
        response.raise_for_status()
        return hh_rss_records(response.content)

    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        results = await asyncio.gather(*(search(client, query) for query in HH_QUERIES), return_exceptions=True)
    successful = [result for result in results if isinstance(result, list)]
    if not successful:
        raise SourceUnavailable("Не удалось получить RSS вакансий hh.ru")
    return list({record.external_id: record for batch in successful for record in batch}.values())


def dondevconf_record(html):
    page = BeautifulSoup(html, "html.parser")
    title = page.find("meta", property="og:title")
    description = page.find("meta", property="og:description")
    if not title or not description or not title.get("content") or not description.get("content"):
        raise SourceUnavailable("На сайте DonDevConf не найдено описание митапа")
    date_pattern = r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(20\d{2})"
    day = next((match for line in page.stripped_strings
                if (match := re.fullmatch(date_pattern, line, re.I))), None)
    if not day or "Ростов-на-Дону" not in page.get_text(" ", strip=True):
        raise SourceUnavailable("На сайте DonDevConf не подтверждены дата и город митапа")
    try:
        ends_at = datetime(int(day[3]), MONTHS.index(day[2].casefold()) + 1, int(day[1]),
                           23, 59, 59, tzinfo=MOSCOW)
    except ValueError as exc:
        raise SourceUnavailable("На сайте DonDevConf не удалось распознать дату митапа") from exc
    content = page.get_text(" ", strip=True)
    paid = bool(re.search(r"стоимост\w*\s+билет", content, re.I))
    heading = page.find("h1")
    title_text = heading.get_text(" ", strip=True) if heading else title["content"].strip()
    description_text = next((line for line in page.stripped_strings
                             if line.startswith("Актуальные доклады")), description["content"])
    published_topics = list(dict.fromkeys(
        name for tag in page.select('span[class$="_tagTitle"]')
        if (name := tag.get_text(" ", strip=True)) and len(name) <= 80
    ))[:20]
    return RawContentCreate(
        source_type="website", external_id=f"dondevconf:code:{ends_at.date()}", source_url=DONDEVCONF_URL,
        raw_text=f"Митап: {title_text}\n{description_text}\nКогда: {day[0]}",
        ingest_metadata={"title": title_text, "ends_at": ends_at.isoformat(), "registration": "announced",
                         "conditions": "Участие платное. Подробности на сайте организатора." if paid else "",
                         "city": "Ростов-на-Дону", "format": "onsite", "published_topics": published_topics,
                         "topic_text": "\n".join([description_text, *published_topics])},
    )


async def read_dondevconf():
    async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
        try:
            response = await client.get(DONDEVCONF_URL)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise SourceUnavailable("Не удалось открыть страницу организатора DonDevConf") from exc
    return [dondevconf_record(response.text)]
