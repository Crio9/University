from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import RawContent, ShortlistFeedback, Tag
from app.schemas.raw_content import RawContentCreate
from app.services.processing import pending_raw_ids
from app.services.student_sources import DONDEVCONF_URL, SourceUnavailable
from tests.test_ingest import env  # noqa: F401 - pytest fixture

DAILY = "/api/v1/student/daily"


@pytest.mark.asyncio
async def test_daily_demo_reactions_and_next_day(env, monkeypatch):
    from app.api import daily_shortlist

    monkeypatch.setattr(daily_shortlist.settings, "STUDENT_DEMO", True)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "AI_DATA"))

    demo = {"demo": True}
    assert (await client.post(DAILY, headers=headers, json=demo)).status_code == 202
    assert (await client.get(DAILY, headers=headers)).json()["status"] == "profile_needed"
    profile = {"course": 3, "interest_ids": [topic]}
    assert (await client.put("/api/v1/profile/student", headers=headers, json=profile)).is_success
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["status"] == "ready"
    assert result["demo"]
    assert {item["title"] for item in result["items"]} == {
        "Разбор кейса по аналитике", "Стажировка по анализу данных", "Хакатон по ML",
    }

    item = result["items"][0]
    assert (await client.get(item["source_url"])).is_success
    assert "Учебный пример" in (await client.get(item["action_url"])).text
    for kind in ("opened", "clicked", "dismissed"):
        reply = await client.post(DAILY + "/feedback", headers=headers, json={
            "raw_id": item["id"], "kind": kind, "reason": "Уже видел",
        })
        assert reply.is_success
    refreshed = (await client.get(DAILY, headers=headers)).json()
    assert [row["id"] for row in refreshed["items"]] == [row["id"] for row in result["items"]]
    assert refreshed["items"][0]["feedback"] == "dismissed"

    async with env["Session"]() as db:
        events = {entry.kind: entry.reason for entry in await db.scalars(select(ShortlistFeedback))}
        assert events == {"opened": None, "clicked": None, "dismissed": "Уже видел"}

    real_day = daily_shortlist.moscow_day
    monkeypatch.setattr(daily_shortlist, "moscow_day", lambda now: real_day(now) + timedelta(days=1))
    new_day = (await client.get(DAILY, headers=headers)).json()
    assert new_day["status"] == "new" and new_day["demo"]
    assert (await client.post(DAILY, headers=headers, json=demo)).status_code == 202
    next_picks = (await client.get(DAILY, headers=headers)).json()["items"]
    assert len(next_picks) == 2
    assert item["id"] not in [row["id"] for row in next_picks]


@pytest.mark.asyncio
async def test_daily_distinguishes_partial_error_and_empty_results(env, monkeypatch):
    async def fetch(source, export_text=None):
        if source.username == "it_61job":
            raise SourceUnavailable("Превью недоступно")
        return []

    monkeypatch.setattr("app.services.shortlist_collection.read_student_source", fetch)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    await client.put("/api/v1/profile/student", headers=headers, json={"course": 3, "interest_ids": [topic]})
    bad = {"platform": "telegram", "username": "it_61job"}
    good = {"platform": "vk", "username": "hackrnd"}
    assert (await client.post(DAILY, headers=headers, json={"sources": [bad, good]})).status_code == 202
    partial = (await client.get(DAILY, headers=headers)).json()
    assert partial["status"] == "ready" and partial["items"] == []
    assert [row["status"] for row in partial["report"]] == ["error", "ok"]
    assert (await client.post(DAILY, headers=headers, json={"sources": [bad]})).status_code == 202
    assert (await client.get(DAILY, headers=headers)).json()["status"] == "error"


@pytest.mark.asyncio
async def test_live_nvidia_adds_an_event_topic_and_leaves_chat_text_local(env, monkeypatch):
    from app.api import daily_shortlist

    now = datetime.now(timezone.utc)
    event = RawContentCreate(
        source_type="website", external_id="event", source_url=DONDEVCONF_URL,
        raw_text="Митап DonDevConf\nДоклады по Backend.\nРегистрация открыта.",
        source_published_at=now,
        ingest_metadata={"published_topics": ["Архитектура", "Инфраструктура и деплой"]},
    )
    telegram = RawContentCreate(
        source_type="telegram", external_id="a:10", source_url="https://t.me/example_channel/10",
        raw_text="Вакансия DevOps-инженера", source_published_at=now,
        ingest_metadata={"published_topics": ["Текст чата"]},
    )

    async def fetch(source, export_text):
        return [event] if source.platform == "website" else [telegram]

    attempts = []

    async def complete_json(provider, prompt, payload):
        attempts.append(payload)
        if len(attempts) > 1:
            return {"matches": [{"topic": "SECURITY", "published_topic": "Фраза, которой нет в программе"}]}
        return {"matches": [{"topic": "DEVOPS", "published_topic": "Инфраструктура и деплой"}]}

    monkeypatch.setattr(daily_shortlist.settings, "NVIDIA_API_KEY", "test-token")
    monkeypatch.setattr("app.services.shortlist_collection.read_student_source", fetch)
    monkeypatch.setattr("app.services.student_classifier.NVIDIAAIProvider.complete_json", complete_json)

    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "DEVOPS"))
    assert (await client.put("/api/v1/profile/student", headers=headers,
                             json={"course": 3, "interest_ids": [topic]})).is_success
    sources = [{"platform": "website", "username": DONDEVCONF_URL},
               {"platform": "telegram", "username": "example_channel"}]
    assert (await client.post(DAILY, headers=headers, json={"sources": sources})).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["classifier"] == "nvidia_live"
    assert attempts == [{"published_topics": ["Архитектура", "Инфраструктура и деплой"]}]
    assert {item["source_url"]: item["nvidia_topics"] for item in result["items"]} == {
        event.source_url: ["DEVOPS"], telegram.source_url: [],
    }

    assert (await client.post(DAILY, headers=headers, json={"sources": sources, "retry": True})).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["classifier"] == "fallback"
    assert [item["source_url"] for item in result["items"]] == [telegram.source_url]


@pytest.mark.asyncio
async def test_nvidia_interest_suggestions_do_not_save_the_profile(env, monkeypatch):
    from app.api import daily_shortlist

    async def complete_json(provider, prompt, payload):
        assert payload == {"interests": "Делал API на FastAPI, хочу стажировку"}
        return {"topics": ["BACKEND"], "preferred_types": ["internship"], "preferred_job_levels": []}

    monkeypatch.setattr(daily_shortlist.settings, "NVIDIA_API_KEY", "test-token")
    monkeypatch.setattr("app.services.student_classifier.NVIDIAAIProvider.complete_json", complete_json)
    client, headers = env["client"], env["student"]
    profile_url = "/api/v1/profile/me"
    before = (await client.get(profile_url, headers=headers)).json()
    url = "/api/v1/student/interest-suggestions"
    body = {"text": "Делал API на FastAPI, хочу стажировку"}
    assert (await client.post(url, json=body)).status_code == 401
    response = await client.post(url, headers=headers, json=body)
    assert response.status_code == 200 and response.json()["topics"] == ["BACKEND"]
    assert (await client.get(profile_url, headers=headers)).json() == before


@pytest.mark.asyncio
async def test_default_preset_reads_all_six_sources_and_keeps_the_manual_limit(env, monkeypatch):
    from app.api import daily_shortlist

    async def fetch(source, export_text=None):
        return []

    monkeypatch.setattr("app.services.shortlist_collection.read_student_source", fetch)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    assert (await client.put("/api/v1/profile/student", headers=headers,
                             json={"course": 3, "interest_ids": [topic]})).is_success

    body = {"preset": "default"}
    assert (await client.post(DAILY, headers=headers, json=body)).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["status"] == "ready" and result["classifier"] == "rules" and result["preset"] == "default"
    sources = [row["source"] for row in result["report"]]
    assert result["sources"] == sources and len(sources) == 6
    assert {source["username"] for source in sources} == {
        "https://hh.ru/search/vacancy/rss?area=76", "aston_trainee", "https://ddconf.ru/dondevconf-code",
        "rndtechevents", "hackrnd", "ci_jobs",
    }
    assert (await client.post(DAILY, headers=headers, json={"sources": sources})).status_code == 422
    assert (await client.post(DAILY, headers=headers, json=body | {"sources": sources[:1]})).status_code == 422
    assert (await client.post(DAILY, headers=headers, json=body | {"use_ai": True})).status_code == 422

    real_day = daily_shortlist.moscow_day
    monkeypatch.setattr(daily_shortlist, "moscow_day", lambda now: real_day(now) + timedelta(days=1))
    next_day = (await client.get(DAILY, headers=headers)).json()
    assert next_day["status"] == "new" and next_day["preset"] == "default"
    assert (await client.post(DAILY, headers=headers, json={"preset": next_day["preset"]})).status_code == 202
    assert (await client.get(DAILY, headers=headers)).json()["report"] == result["report"]


@pytest.mark.asyncio
async def test_staff_pending_queue_does_not_pick_student_collection(env):
    async with env["Session"].begin() as db:
        student_row = RawContent(source_type="telegram", external_id="student:1", raw_text="student source",
                                 ingest_metadata={"student_collection": True})
        staff_row = RawContent(source_type="telegram", external_id="staff:1", raw_text="staff source")
        db.add_all([student_row, staff_row])
        await db.flush()
        assert await pending_raw_ids(db, 20) == [staff_row.id]


@pytest.mark.asyncio
async def test_live_telegram_ai_supplies_topics_before_keyword_filter(env, monkeypatch):
    from app.api import daily_shortlist
    from app.core.config import settings
    from app.services.student_classifier import StudentProposal

    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test")
    monkeypatch.setattr(settings, "STUDENT_TELEGRAM_AI", True)
    now = datetime.now(timezone.utc)
    past, future = now - timedelta(days=2), now + timedelta(days=5)

    def announcement(message_id, date):
        return RawContentCreate(
            source_type="telegram", external_id=f"example_chat:{message_id}",
            source_url=f"https://t.me/example_chat/{message_id}", source_published_at=now,
            raw_text=f"HackConf\nКогда: {date.day} {MONTHS[date.month - 1]} {date.year}"
                     "\nДоклады про очереди, протоколы и проектирование сервисов.",
            ingest_metadata={"channel": "example_chat"},
        )

    from app.services.publication import MONTHS

    from app.services.student_sources import read_telegram

    async def read(source, export_text):
        if export_text is not None:
            return await read_telegram(source.username, export_text)
        return [announcement(1, future), announcement(2, past)]

    batches = []

    async def classify(posts):
        batches.append([post.external_id for post in posts])
        return {0: StudentProposal(kind="open_call", type="event", topics=["BACKEND"], priority=3)}

    monkeypatch.setattr("app.services.shortlist_collection.read_student_source", read)
    monkeypatch.setattr("app.services.shortlist_collection.classify_telegram_batch", classify)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    await client.put("/api/v1/profile/student", headers=headers, json={"course": 3, "interest_ids": [topic]})
    payload = {"sources": [{"platform": "telegram", "username": "example_chat"}]}
    assert (await client.post(DAILY, headers=headers, json=payload)).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["classifier"] == "nvidia_telegram"
    card, = result["items"]
    assert card["source_url"] == "https://t.me/example_chat/1" and card["type"] == "event"
    assert batches == [["example_chat:1", "example_chat:2"], ["example_chat:2"]]

    import json

    export = json.dumps({"messages": [{
        "id": 3, "type": "message", "date_unixtime": str(int(now.timestamp())),
        "text": announcement(3, future).raw_text,
    }]})
    exported = payload | {"telegram_exports": {"example_chat": export}}
    assert (await client.post(DAILY, headers=headers, json=exported)).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["classifier"] == "nvidia_telegram" and result["telegram_ai_available"]
    assert [card["source_url"] for card in result["items"]] == ["https://t.me/example_chat/3"]
    assert batches[-1] == ["example_chat:3"]


@pytest.mark.asyncio
async def test_daily_accepts_8_mib_telegram_export(env):
    from app.api.daily_shortlist import MAX_TELEGRAM_EXPORT_BYTES

    channel = "example_chat"
    text = '{"messages":[]}'
    text += " " * (MAX_TELEGRAM_EXPORT_BYTES - len(text))
    payload = {"sources": [{"platform": "telegram", "username": channel}],
               "telegram_exports": {channel: text}}
    assert (await env["client"].post(DAILY, headers=env["student"], json=payload)).status_code == 202

    # The character count is still under the limit, but the UTF-8 bytes are not.
    payload["telegram_exports"][channel] = "я" * (MAX_TELEGRAM_EXPORT_BYTES // 2 + 1)
    assert (await env["client"].post(DAILY, headers=env["student"], json=payload)).status_code == 422


@pytest.mark.asyncio
async def test_default_prepared_catalog_works_without_fetching_or_process_cache(env, monkeypatch):
    from app.api import daily_shortlist
    from app.models import PreparedCatalog
    from app.services.prepared_catalog import CatalogSnapshot
    from app.services.shortlist_demo import demo_records
    from app.services.student_opportunities import source_candidate

    monkeypatch.setattr(daily_shortlist.settings, "STUDENT_PREPARED_CATALOG", True)
    now = datetime.now(timezone.utc)
    candidate = source_candidate(demo_records("http://test", now)[0], now)
    snapshot = CatalogSnapshot(prepared_at=now, candidates=[candidate], report=[])
    async with env["Session"].begin() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "AI_DATA"))
        db.add(PreparedCatalog(id=1, prepared_at=now, **snapshot.model_dump(mode="json", exclude={"prepared_at"})))

    async def fail_if_fetched(*_):
        pytest.fail("A prepared catalog must not fetch sources")

    monkeypatch.setattr("app.services.shortlist_collection.read_student_source", fail_if_fetched)
    client, headers = env["client"], env["student"]
    state = (await client.get(DAILY, headers=headers)).json()
    assert state["prepared_available"] and state["preset"] == "default"
    assert (await client.post(DAILY, headers=headers, json={"preset": "default"})).status_code == 202
    assert (await client.put(
        "/api/v1/profile/student", headers=headers, json={"course": 3, "interest_ids": [topic]},
    )).is_success
    assert (await client.get(DAILY, headers=headers)).json()["classifier"] == "prepared"
    response = await client.post(DAILY + "/feedback", headers=headers, json={"raw_id": candidate.id, "kind": "opened"})
    assert response.is_success
