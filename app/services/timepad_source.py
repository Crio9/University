"""Read the public Timepad events API as raw opportunities."""
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, ValidationError

from app.schemas.raw_content import RawContentCreate
from app.services.announcement_identity import event_key
from app.services.catalog_sources import SOURCES
from app.services.university import audience_key

CITY = "Ростов-на-Дону"
IT_CATEGORY = "ит и интернет"


class TimepadItem(BaseModel):
    id: int
    name: str
    url: HttpUrl
    created_at: AwareDatetime | None = None
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None
    description_short: str | None = None
    description_html: str | None = None
    location: dict | None = None
    organization: dict | None = None
    categories: list[dict] = Field(default_factory=list)
    registration_data: dict | None = None


def to_raw(item: TimepadItem, now: datetime, include_past: bool) -> RawContentCreate | None:
    location = item.location or {}
    city = location.get("city") or ""
    if audience_key(city) != audience_key(CITY) or (not include_past and item.starts_at < now):
        return None
    if not any(str(category.get("name", "")).casefold() == IT_CATEGORY for category in item.categories):
        return None
    url = str(item.url)
    if event_key(url) != f"timepad:{item.id}":
        return None
    registration = item.registration_data or {}
    description = BeautifulSoup(item.description_html or "", "html.parser").get_text("\n", strip=True)
    original = [item.name, item.description_short, description, city, location.get("address")]
    return RawContentCreate(
        source_type="timepad", external_id=str(item.id), source_url=url,
        source_published_at=item.created_at,
        raw_text="\n".join(dict.fromkeys(value for value in original if value)),
        ingest_metadata={
            "catalog_source": "timepad", "organizer_url": (item.organization or {}).get("url"),
            "starts_at": item.starts_at.isoformat(), "ends_at": item.ends_at.isoformat() if item.ends_at else None,
            "registration": registration.get("registration_status"),
        },
    )


async def fetch_timepad(limit: int, event_ids: list[int] | None = None) -> list[RawContentCreate]:
    now = datetime.now(timezone.utc)
    params = {"cities": CITY, "limit": limit, "sort": "+starts_at"}
    if event_ids:
        params["event_ids"] = ",".join(map(str, event_ids))
    else:
        params["starts_at_min"] = now.isoformat()
        params["limit"] = min(limit * 5, 100)
    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0)) as client:
        response = await client.get(SOURCES["timepad"].url, params=params)
        response.raise_for_status()
    values = response.json()["values"]
    if not isinstance(values, list):
        raise ValueError("Expected a Timepad event list")
    records = []
    for value in values:
        try:
            event = TimepadItem.model_validate(value)
        except ValidationError:
            continue
        if record := to_raw(event, now, include_past=bool(event_ids)):
            records.append(record)
    return records[:limit]
