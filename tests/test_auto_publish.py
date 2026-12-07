from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from tests.test_sprint2_flow import flow_env
from app.schemas.opportunity import OpportunityFields
from app.models import RawContent
from app.schemas.opportunity import ReviewedOpportunity
from app.services.publication import classify_publication
from scripts import publish_ready


MOSCOW = ZoneInfo("Europe/Moscow")


def deadline_in(days):
    return (datetime.now(MOSCOW) + timedelta(days=days)).replace(hour=23, minute=59, second=59, microsecond=0)


@pytest.mark.parametrize("text,fmt,city,days,expected", [
    ("Онлайн-хакатон, регистрация открыта. Заявки до {date}", "online", None, 3, "published"),
    ("Приглашаем на онлайн-стажировку. Регистрация открыта. Заявки до {date}", "online", None, 3, "published"),
    ("Онлайн-хакатон. Регистрация открыта. Регистрация завершается {date}", "online", None, 3, "published"),
    ("В Ростове-на-Дону открыт набор на стажировку. Приём заявок до {date}", "onsite", "Ростов-на-Дону", 4, "published"),
    ("Открыт набор, регистрация онлайн. Заявки до {date}", "online", None, 3, "draft"),
    ("Онлайн-хакатон, регистрация открыта. Заявки до {date}. Набор на хакатон закрыт.", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация пока не открыта. Заявки до {date}", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта. Заявки до {date}. Билеты закончились.", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация откроется завтра. Заявки до {date}", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта с {date}. Заявки до {date}", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта. Финал {date}", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта. Заявки до 2099-10-01", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта. Заявки до {date} в 12:00 МСК", "online", None, 3, "draft"),
    ("Онлайн-хакатон. Регистрация открыта. Заявки до {date}. Заявки до 2099-10-01", "online", None, 3, "draft"),
    ("Онлайн-хакатон, регистрация открыта. Заявки до {date}", "online", None, -3, "draft"),
])
def test_source_evidence(text, fmt, city, days, expected):
    deadline = deadline_in(days)
    text = text.format(date=deadline.date().isoformat())
    raw = SimpleNamespace(source_url="https://example.org/call", raw_text=text)
    proposal = OpportunityFields(type="hackathon", kind="open_call", title="Тест",
                                 summary=text, city=city, format=fmt,
                                 deadline=deadline)
    card = classify_publication(raw, proposal)
    assert card.status == expected
    assert card.instructions_in_source == (expected == "published")


@pytest.mark.asyncio
async def test_import_appears_without_staff_patch_and_respects_archive(flow_env):
    from tests.test_ai_classification import valid_result

    client = flow_env["client"]
    staff = flow_env["staff"]
    student = flow_env["users"]["iot3"]
    deadline = deadline_in(3)
    proposal = dict(type="hackathon", format="online", title="Хакатон",
                    summary="Онлайн-хакатон", kind="open_call", topics=["AI_DATA"],
                    deadline=deadline.isoformat())
    flow_env["provider"].result = valid_result(opportunity=proposal)
    raw = {"channel": "demo_channel", "messages": [{
        "message_id": 10, "published_at": datetime.now(timezone.utc).isoformat(),
        "text": f"Онлайн-хакатон. Регистрация открыта. Заявки до {deadline:%d.%m.%Y}",
    }]}
    response = await client.post("/api/v1/ingest/import", json=raw, headers=staff)
    assert response.json()["inserted"] == 1
    feed = await client.get("/api/v1/opportunities?view=all", headers=student)
    item, = feed.json()["items"]
    key = item["id"]
    detail = f"/api/v1/opportunities/{key}"
    assert (await client.get(detail, headers=student)).json()["source_url"] == "https://t.me/demo_channel/10"
    archive = await client.patch(f"/api/v1/staff/opportunities/{key}", headers=staff, json={"status": "archived"})
    assert archive.is_success
    assert (await client.post("/api/v1/ingest/import", json=raw, headers=staff)).json()["duplicates"] == 1
    assert (await client.get(detail, headers=student)).status_code == 404


@pytest.mark.asyncio
async def test_batch_publication_respects_staff_and_unknown_origin(flow_env, monkeypatch):
    session = flow_env["Session"]
    monkeypatch.setattr(publish_ready, "AsyncSessionLocal", session)
    deadline = deadline_in(3)
    fields = OpportunityFields(
        title="Хакатон", summary="Онлайн-хакатон", type="hackathon",
        format="online", kind="open_call", deadline=deadline,
    )
    draft = ReviewedOpportunity.model_validate(fields.model_dump())
    async with session.begin() as db:
        rows = []
        for index, edited in enumerate([False, True, None, False]):
            source = f"Онлайн-хакатон. Регистрация открыта. Заявки до {deadline:%Y-%m-%d}"
            if index == 3:
                source += ". Регистрация на мероприятие закрыта."
            rows.append(RawContent(
                source_type="website", source_url=f"https://example.org/{index}", raw_text=source,
                ai_result={"opportunity": fields.model_dump(mode="json")},
                opportunity_review=draft.model_dump(mode="json"), opportunity_edited=edited,
            ))
        db.add_all(rows)
        await db.flush()
        ids = [row.id for row in rows]

    await publish_ready.publish_ready()

    async with session() as db:
        states = [(await db.get(RawContent, key)).opportunity_review["status"] for key in ids]
    assert states == ["published", "draft", "draft", "draft"]
