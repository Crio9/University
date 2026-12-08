import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.models import DailyShortlist, RawContent, Tag
from app.services.student_sources import read_telegram
from app.services.telegram_source import TelegramFetchError, TelegramMessage
from tests.test_ingest import env  # noqa: F401 - pytest fixture


DAILY = "/api/v1/student/daily"


@pytest.mark.asyncio
async def test_public_telegram_keeps_later_candidates_within_fetch_limit(monkeypatch):
    fetched = []
    now = datetime.now(timezone.utc)

    async def fetch(username, limit, *, page_limit):
        assert username == "example_channel"
        assert limit == 120 and page_limit == 6
        batches = [
            TelegramMessage(username, 5, "Разговор о погоде", now),
            TelegramMessage(username, 4, "Вакансия Junior Backend", now),
            TelegramMessage(username, 3, "Обсуждение", now),
            TelegramMessage(username, 2, "Ещё обсуждение", now),
            TelegramMessage(username, 1, "Вакансия Junior Backend", now),
        ]
        for message in batches:
            fetched.append(message)
        return fetched

    monkeypatch.setattr("app.services.student_sources.fetch_channel_messages", fetch)
    records = await read_telegram("example_channel")
    assert [record.external_id for record in records] == [
        "example_channel:5", "example_channel:4", "example_channel:3", "example_channel:2", "example_channel:1",
    ]


@pytest.mark.asyncio
async def test_desktop_export_produces_cards_without_saving_posts(env, monkeypatch):
    now = datetime.now(timezone.utc)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "AI_DATA"))

    async def no_preview(*args, **kwargs):
        raise TelegramFetchError("No preview")

    monkeypatch.setattr("app.services.student_sources.fetch_channel_messages", no_preview)
    sources = {"sources": [{"platform": "telegram", "username": "https://t.me/it_61job"}]}
    assert (await client.post(DAILY, json=sources)).status_code == 401
    assert (await client.post(DAILY, json=sources, headers=headers)).status_code == 202
    blocked = (await client.get(DAILY, headers=headers)).json()
    assert blocked["status"] == "error" and "Telegram Desktop" in blocked["report"][0]["reason"]

    def message(id, text, **fields):
        return {"id": id, "type": "message", "date_unixtime": str(int(now.timestamp())), "text": text, **fields}

    export = json.dumps({"messages": [
        message(1, "Обсуждение по аналитике", from_id="user123"),
        message(2, "Итоги хакатона по AI", from_id="user123"),
        message(3, "Набираем на стажировку по аналитике только студентов первого курса."),
        message(4, ["Приглашаем на семинар по AI. Регистрация открыта.\n",
                    {"type": "text_link", "text": "Подать заявку", "href": "https://example.org/form"}]),
    ]})
    payload = sources | {"telegram_exports": {"@it_61job": export}}
    assert (await client.post(DAILY, json=payload, headers=headers)).status_code == 202
    assert (await client.get(DAILY, headers=headers)).json()["status"] == "profile_needed"

    profile = "/api/v1/profile/student"
    assert (await client.put(profile, headers=headers, json={"course": 3, "interest_ids": [topic]})).is_success
    third = (await client.get(DAILY, headers=headers)).json()
    assert third["status"] == "ready" and third["classifier"] == "rules"
    assert [[item["source_url"], item["action_url"]] for item in third["items"]] == [
        ["https://t.me/it_61job/4", "https://example.org/form"],
    ]
    assert (await client.put(profile, headers=headers, json={"course": 1})).is_success
    first = (await client.get(DAILY, headers=headers)).json()
    assert len(first["items"]) == 2

    async with env["Session"]() as db:
        assert await db.scalar(select(func.count()).select_from(RawContent)) == 0
        run = (await db.scalars(select(DailyShortlist))).one()
        assert run.raw_ids == [] and run.items is None
        assert run.sources == [{"platform": "telegram", "username": "it_61job"}]
        assert "user123" not in repr(run.report)


@pytest.mark.asyncio
async def test_export_scans_past_noise_and_levels_filter_jobs_only(env):
    now = datetime.now(timezone.utc)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    entries = [
        {"id": 1, "text": "#вакансия #backend\nSenior Backend Developer"},
        {"id": 2, "text": "Вакансия Junior Backend"},
        {"id": 3, "text": "Приглашаем на Backend-семинар. Регистрация открыта."},
    ] + [{"id": index, "text": "Разговор о погоде"} for index in range(4, 240)]
    for entry in entries:
        entry.update(type="message", date_unixtime=str(int(now.timestamp())))
    payload = {"sources": [{"platform": "telegram", "username": "example_channel"}],
               "telegram_exports": {"example_channel": json.dumps({"messages": entries})}}
    assert (await client.post(DAILY, json=payload, headers=headers)).is_success

    route = "/api/v1/profile/student"
    assert (await client.put(route, headers=headers, json={"course": 3, "interest_ids": [topic]})).is_success
    any_level = (await client.get(DAILY, headers=headers)).json()
    assert any_level["report"][0]["received"] == len(entries)
    assert {tuple(item["job_levels"]) for item in any_level["items"]} == {("senior",), ("junior",), ()}

    assert (await client.put(route, headers=headers, json={"preferred_job_levels": ["senior"]})).is_success
    senior = (await client.get(DAILY, headers=headers)).json()
    assert {tuple(item["job_levels"]) for item in senior["items"]} == {("senior",), ()}
    assert (await client.put(route, headers=headers, json={"course": 2})).json()["profile"]["preferred_job_levels"] == ["senior"]
