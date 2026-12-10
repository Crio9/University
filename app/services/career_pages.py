"""Read explicitly open tracks from official career pages for catalog preparation."""

from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

from app.schemas.raw_content import RawContentCreate
from app.services.student_sources import SourceUnavailable

YANDEX_INTERNSHIPS = "https://yandex.ru/yaintern/internship"
TBANK_INTERNSHIPS = "https://education.tbank.ru/start/"


async def read_yandex_internships():
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        response = await client.get(YANDEX_INTERNSHIPS)
        response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    headings = soup.find_all("h4")
    if not headings:
        raise SourceUnavailable("Не найдена разметка направлений на странице Яндекса.")
    now = datetime.now(timezone.utc)
    records = {}
    for heading in headings:
        block = next(
            (parent for parent in heading.parents
             if len(parent.find_all("h4")) == 1
             and "набор открыт" in parent.get_text(" ", strip=True).casefold()),
            None,
        )
        if block is None:
            continue
        name = heading.get_text(" ", strip=True)
        title = f"Стажировка в Яндексе — {name}"
        description = heading.parent.get_text(" ", strip=True).removeprefix(name).strip()
        records[name] = RawContentCreate(
            source_type="website", external_id=f"yandex-intern:{name}", source_url=YANDEX_INTERNSHIPS,
            source_published_at=now,
            raw_text=f"{title}\n{description}\nНабор открыт. Подать заявку: {YANDEX_INTERNSHIPS}",
            ingest_metadata={"title": title, "registration": "announced", "links": [YANDEX_INTERNSHIPS]},
        )
    return list(records.values())


async def read_tbank_internships():
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        response = await client.get(TBANK_INTERNSHIPS)
        response.raise_for_status()
    # The program overview describes the tracks; individual current openings need confirmation.
    return []
