from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.api import catalog_ingest
from app.services.telegram_source import TelegramFetchError, TelegramMessage
from app.services.timepad_source import TimepadItem, to_raw
from tests.test_ai_classification import valid_result
from tests.test_sprint2_flow import flow_env


def test_timepad_filters_and_keeps_provenance():
    now = datetime.now(timezone.utc)
    item = TimepadItem(
        id=165, name="Митап по DevOps", url="https://event-owner.timepad.ru/event/165/",
        created_at=now, starts_at=now + timedelta(days=1),
        location={"city": "Ростов-на-Дону", "address": "площадь Гагарина"},
        organization={"url": "https://event-owner.timepad.ru/"},
        categories=[{"name": "ИТ и интернет"}], description_html="<p>Доклады по эксплуатации</p>",
    )
    raw = to_raw(item, now, include_past=False)
    assert raw.external_id == "165" and raw.source_published_at == now
    assert raw.ingest_metadata["organizer_url"] == "https://event-owner.timepad.ru/"
    assert "Доклады по эксплуатации" in raw.raw_text
    assert to_raw(item.model_copy(update={"location": {"city": "Москва"}}), now, False) is None
    assert to_raw(item.model_copy(update={"starts_at": now - timedelta(days=1)}), now, False) is None
    assert to_raw(item.model_copy(update={"categories": [{"name": "Спорт"}]}), now, False) is None


@pytest.mark.asyncio
async def test_sync_isolates_source_failures_and_deduplicates_catalog(flow_env, monkeypatch):
    env = flow_env
    now = datetime.now(timezone.utc)
    caption = "Митап о данных в Ростове-на-Дону"
    event_url = "https://event-owner.timepad.ru/event/165/"
    item = TimepadItem(
        id=165, name="Митап о данных", url=event_url, starts_at=now + timedelta(days=1),
        location={"city": "Ростов-на-Дону"}, categories=[{"name": "ИТ и интернет"}],
    )

    async def fetch(channel, limit):
        if channel == "dstu_live":
            raise TelegramFetchError("preview unavailable")
        return [TelegramMessage(channel, 22, caption, now,
                                (event_url + "?utm_source=telegram#register",))]

    async def timepad(limit, event_ids):
        return [to_raw(item, now, False)]

    monkeypatch.setattr(catalog_ingest, "fetch_channel_messages", fetch)
    monkeypatch.setattr(catalog_ingest, "fetch_timepad", timepad)
    env["provider"].result = valid_result(opportunity={
        "type": "event", "title": "Митап о данных", "summary": "Доклады",
        "topics": ["AI_DATA"], "format": "onsite", "city": "Ростов-на-Дону",
        "kind": "announcement",
    })
    client, staff, student = env["client"], env["staff"], env["users"]["iot3"]
    route = "/api/v1/ingest/sources/sync"
    assert (await client.post(route, json={}, headers=student)).status_code == 403
    report = (await client.post(route, json={"limit": 2}, headers=staff)).json()
    assert report["dstu_live"]["status"] == "error"
    assert report["timepad"]["status"] == report["rndtechevents"]["status"] == "ok"
    first, = report["rndtechevents"]["raw_ids"]
    canonical, = report["timepad"]["raw_ids"]
    repeats = (await client.post(route, json={}, headers=staff)).json()
    assert repeats["timepad"]["duplicates"] == repeats["rndtechevents"]["duplicates"] == 1

    queue = (await client.get("/api/v1/staff/opportunities", headers=staff)).json()
    assert {row["announcement_key"] for row in queue} == {"timepad:165"}
    assert all("deadline_missing" in row["publication_reasons"] for row in queue)
    assert not (await client.get("/api/v1/opportunities?view=all", headers=student)).json()["items"]
    caption += ". Уточнение программы"
    update = (await client.post(route, json={}, headers=staff)).json()
    assert update["rndtechevents"]["updated"] == 1
    assert update["rndtechevents"]["raw_ids"] == [first]
    for raw_id in (first, canonical):
        publication = {"status": "published", "instructions_in_source": True,
                       "event_start": item.starts_at.isoformat()}
        result = await client.patch(f"/api/v1/staff/opportunities/{raw_id}", json=publication, headers=staff)
        assert result.is_success
    caption += ". Новая версия"
    again = (await client.post(route, json={}, headers=staff)).json()
    assert again["rndtechevents"]["updated"] == 0
    assert again["timepad"]["raw_ids"] == [canonical]
    feed = (await client.get("/api/v1/opportunities?view=all", headers=student)).json()["items"]
    assert [row["id"] for row in feed] == [canonical]


@pytest.mark.asyncio
async def test_timepad_timeout_and_empty_preview_are_reported_individually(flow_env, monkeypatch):
    async def fetch(channel, limit):
        return []

    async def timepad(limit, event_ids):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(catalog_ingest, "fetch_channel_messages", fetch)
    monkeypatch.setattr(catalog_ingest, "fetch_timepad", timepad)
    response = await flow_env["client"].post("/api/v1/ingest/sources/sync", json={}, headers=flow_env["staff"])
    assert response.json()["timepad"]["reason"] == "timeout"
    assert response.json()["dstu_live"]["status"] == "empty"
