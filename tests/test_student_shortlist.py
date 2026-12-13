import json
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.models import DailyShortlist, RawContent, Tag
from app.services.student_classifier import StudentLabel
from app.services.student_opportunities import source_candidate
from app.services.student_sources import dondevconf_record, hh_rss_records, read_telegram, telegram_record
from app.services.telegram_source import TelegramFetchError, TelegramMessage
from tests.test_ingest import env  # noqa: F401 - pytest fixture


DAILY = "/api/v1/student/daily"


@pytest.mark.asyncio
async def test_public_telegram_keeps_later_candidates_within_fetch_limit(monkeypatch):
    fetched = []
    now = datetime.now(timezone.utc)

    async def fetch(username, limit, *, page_limit, time_budget):
        assert username == "example_channel"
        assert limit == 240 and page_limit == 12 and time_budget == 30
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
    sources = {"sources": [{"platform": "telegram", "username": "t.me/it_61job"}]}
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
        message(4, ["Приглашаем на митап по AI. Регистрация открыта.\n",
                    {"type": "text_link", "text": "Подать заявку", "href": "https://example.org/form"}]),
        message(5, "Приглашаем на семинар по AI. Регистрация открыта."),
        message(6, "Аналитик данных | Онлайн-обучение\nПриглашаем на обучение. Потом можно попасть на стажировку."),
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
async def test_private_export_without_username_uses_chat_metadata_and_labelled_event_date(env):
    now = datetime.now(timezone.utc)
    event_day = now.date() + timedelta(days=3)
    month = ("января февраля марта апреля мая июня июля августа сентября октября ноября декабря"
             .split()[event_day.month - 1])
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    assert (await client.put("/api/v1/profile/student", headers=headers,
                             json={"course": 3, "interest_ids": [topic]})).is_success
    upload = json.dumps({
        "id": 1234567890, "name": "Закрытый тестовый канал", "type": "private_channel",
        "messages": [
            {"id": 1, "type": "message", "date_unixtime": str(int(now.timestamp())), "text": ""},
            {"id": 2, "type": "message", "date_unixtime": str(int(now.timestamp())), "text": [
                {"type": "bold", "text": "Хакатон по backend-разработке"},
                "\nПриглашаем студентов принять участие в хакатоне.\n",
                f"📅 Дата: {event_day.day} {month} {event_day.year} года.\n",
                "Подробности участия и регистрации будут опубликованы дополнительно.",
            ]},
        ],
    })
    invalid = await client.post(DAILY, headers=headers, json={"telegram_uploads": ["{}"]})
    assert invalid.status_code == 422 and "Экспортируйте один чат" in invalid.json()["detail"][0]["msg"]
    assert (await client.post(DAILY, headers=headers, json={"telegram_uploads": [upload]})).status_code == 202
    result = (await client.get(DAILY, headers=headers)).json()
    assert result["status"] == "ready"
    assert result["report"][0]["received"] == 1
    assert result["sources"][0]["title"] == "Закрытый тестовый канал"
    card, = result["items"]
    assert card["type"] == "hackathon"
    assert card["event_end"].startswith(event_day.isoformat())
    assert card["source_url"] == "https://t.me/c/1234567890/2"


@pytest.mark.asyncio
async def test_export_scans_past_noise_and_levels_filter_jobs_only(env):
    now = datetime.now(timezone.utc)
    client, headers = env["client"], env["student"]
    async with env["Session"]() as db:
        topic = await db.scalar(select(Tag.id).where(Tag.code == "BACKEND"))
    entries = [
        {"id": 1, "text": "#вакансия #backend\nSenior Backend Developer"},
        {"id": 2, "text": "Вакансия Junior Backend"},
        {"id": 3, "text": "Приглашаем на Backend-митап. Регистрация открыта."},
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


def test_rostov_rss_uses_explicit_title_grade_and_separates_company_from_topic():
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    rss = """<rss><channel>
        <item><title>Разработчик PostgreSQL (Junior+ / Middle-)</title>
        <link>https://hh.ru/vacancy/123</link><pubDate>2026-12-08T12:38:46+03:00</pubDate>
        <description><![CDATA[<p>Вакансия компании: AI Lab</p><p>Регион: Ростов-на-Дону</p>
        <p>Предполагаемый уровень месячного дохода: от 90 000 ₽</p>]]></description></item>
        <item><title>Senior Backend</title><link>https://hh.ru/vacancy/456</link>
        <pubDate>2026-12-08T12:38:46+03:00</pubDate>
        <description><![CDATA[<p>Регион: Москва</p>]]></description></item>
    </channel></rss>"""
    record, = hh_rss_records(rss)
    item = source_candidate(record, now)
    assert item.job_levels == ("junior", "middle")
    assert item.card.topics == ["BACKEND"]
    assert item.card.summary == "Компания: AI Lab. Доход: от 90 000 ₽."
    assert item.card.city == "Ростов-на-Дону"


def test_dondevconf_uses_confirmed_event_date_and_expires():
    html = """<meta property="og:title" content="DonDevConf Code">
        <meta property="og:description" content="Митап с докладами о разработке.">
        <h1>DonDevConf Code</h1><div>20 февраля 2027</div><div>Ростов-на-Дону</div>
        <p>Актуальные доклады о современном фронтенде и бэкенде.</p>
        <span class="sample_tagTitle">AI в разработке</span>
        <p>Ланч входит в стоимость билета.</p>"""
    record = dondevconf_record(html)
    event = source_candidate(record, datetime(2026, 12, 9, tzinfo=timezone.utc))
    assert event.card.type == "event" and event.card.format == "onsite"
    assert set(event.card.topics) == {"AI_DATA", "BACKEND", "FRONTEND"}
    assert event.card.event_end.date().isoformat() == "2027-02-20"
    assert event.card.conditions.startswith("Участие платное.")
    assert source_candidate(record, event.card.event_end + timedelta(seconds=1)) is None


def test_source_summary_omits_invitation_details_and_only_accepts_matching_explicit_timezone():
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    text = ("Java | Стажировка\nВпереди — серверная разработка и разбор кода с наставником.\n"
            "Нужно оконченное высшее образование.\nРегистрация до 20 декабря 2026\n"
            "Подать заявку: https://example.org/form")
    record = TelegramMessage("example_channel", 1, text + "\nРФ UTC+5", now)
    assert source_candidate(telegram_record(record), now) is None
    remote = TelegramMessage("example_channel", 2, text + "\nРФ: удалённо по всей стране.", now)
    card = source_candidate(telegram_record(remote), now).card
    assert card.summary == "Впереди — серверная разработка и разбор кода с наставником."
    assert card.conditions == "Нужно оконченное высшее образование."
    assert card.deadline.day == 20 and card.format == "online"


def test_nvidia_topic_alias_is_canonicalized_but_unknown_codes_fail_validation():
    label = {"index": 4, "kind": "opportunity", "type": "hackathon"}
    assert StudentLabel.model_validate(label | {"topics": ["AI_DATA", "ML"]}).topics == ["AI_DATA"]
    with pytest.raises(ValidationError):
        StudentLabel.model_validate(label | {"topics": ["WEB3"]})


@pytest.mark.asyncio
async def test_telegram_job_needs_grounded_technical_evidence_and_a_meaningful_title(monkeypatch):
    from app.services import student_classifier

    now = datetime.now(timezone.utc)
    texts = [
        "#вакансия #fullstack\nВсем привет!\nFullstack Developer — Example Labs\n"
        "Разработка серверных сервисов на FastAPI и клиентской части на React.",
        "Инженер по стандартизации и контролю эксплуатации оборудования\n"
        "Курорт ищет технического специалиста для подготовки инструкций и карточек оборудования на корпоративном портале.",
        "#резюме #frontend #vue #react\nВсем привет!\nЯ Frontend-разработчик, пишу на Vue. Резюме по запросу.",
        "#вакансия\nДобрый день!\nBackend-разработчик\nПоддержка API на Django.",
    ]
    posts = [telegram_record(TelegramMessage("it_61job", index, text, now))
             for index, text in enumerate(texts, start=1)]

    async def labels(_):
        return {"items": [
            {"index": 0, "kind": "opportunity", "type": "junior_job", "topics": ["BACKEND", "FRONTEND"],
             "title": "Fullstack Developer — Example Labs", "technical_evidence": "Разработка серверных сервисов на FastAPI"},
            {"index": 1, "kind": "opportunity", "type": "junior_job", "topics": ["BACKEND"],
             "title": "Инженер backend", "technical_evidence": "на корпоративном портале"},
            {"index": 2, "kind": "opportunity", "type": "junior_job", "topics": ["FRONTEND"],
             "title": "Всем привет!", "technical_evidence": "пишу на Vue"},
            {"index": 3, "kind": "opportunity", "type": "junior_job", "topics": ["BACKEND"],
             "title": "Выдуманная должность", "technical_evidence": "Поддержка API на Django"},
        ]}

    monkeypatch.setattr(student_classifier, "request_student_labels", labels)
    proposals = await student_classifier.classify_telegram_batch(posts)
    assert 1 not in proposals  # The model mislabelled a resort equipment job.
    candidates = [
        source_candidate(record, now, proposals.get(index), model_classified=index in proposals)
        for index, record in enumerate(posts)
    ]
    assert [candidate.card.title for candidate in candidates if candidate] == [
        "Fullstack Developer — Example Labs", "Backend-разработчик",
    ]
