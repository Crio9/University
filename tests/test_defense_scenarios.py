from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import select

from app.api import catalog_ingest
from app.core.config import settings
from app.models import User
from app.schemas.auth import LoginRequest
from app.services.telegram_source import TelegramMessage
from app.services.university import sync_university_structure
from scripts.prepare_demo import prepare_accounts
from tests.test_ai_classification import valid_result
from tests.test_auto_publish import deadline_in
from tests.test_sprint2_flow import flow_env

API = "/api/v1"


@pytest.mark.asyncio
async def test_prepared_demo_accounts_can_log_in_and_keep_changes(flow_env):
    client = flow_env["client"]
    session = flow_env["Session"]
    accounts = {role: LoginRequest(email=f"demo-{role}@example.org", password=f"test-{role}-password")
                for role in ("student", "staff")}
    async with session.begin() as db:
        await sync_university_structure(db)
        await prepare_accounts(db, accounts)

    async def login(role):
        reply = await client.post(API + "/auth/login", json=accounts[role].model_dump())
        assert reply.is_success
        return {"Authorization": "Bearer " + reply.json()["access_token"]}

    student, staff = await login("student"), await login("staff")
    profile_url = API + "/profile/me"
    profile = (await client.get(profile_url, headers=student)).json()["profile"]
    assert profile["profile_complete"] and profile["study_group_id"] and profile["course"] == 2
    assert profile["preferred_types"] == ["learning"]
    assert (await client.get(profile_url, headers=staff)).json()["role"] == "staff"
    assert (await client.get(API + "/ingest/sources", headers=staff)).is_success
    assert (await client.get(API + "/ingest/sources", headers=student)).status_code == 403
    update = await client.put(API + "/profile/student", headers=student, json={"course": 4})
    assert update.is_success

    async with session.begin() as db:
        before = (await db.execute(select(User.id, User.password_hash).where(
            User.email.in_([account.email for account in accounts.values()])
        ).order_by(User.id))).all()
        await prepare_accounts(db, accounts)
        after = (await db.execute(select(User.id, User.password_hash).where(
            User.email.in_([account.email for account in accounts.values()])
        ).order_by(User.id))).all()
        assert len(after) == 2 and after == before
    saved = (await client.get(profile_url, headers=await login("student"))).json()["profile"]
    assert saved == profile | {"course": 4}


@pytest.mark.asyncio
async def test_student_selects_group_in_university_and_keeps_profile_on_login(flow_env):
    client = flow_env["client"]
    dstu, = (await client.get(API + "/universities?code=DSTU")).json()
    other, = (await client.get(API + "/universities?code=SFEDU")).json()
    group = dstu["faculties"][0]["programs"][0]["groups"][0]
    tags = {row["code"]: row["id"] for row in (await client.get(API + "/tags")).json()}
    credentials = {"email": "defense-group@example.org", "password": "demo-test-password"}
    register = await client.post(API + "/auth/register", json=credentials | {"full_name": "Студент"})
    assert register.is_success

    async def login():
        response = await client.post(API + "/auth/login", json=credentials)
        assert response.is_success
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    student = await login()
    before = (await client.get(API + "/profile/me", headers=student)).json()["profile"]
    assert not before["profile_complete"]
    fields = {"study_group_id": group["id"], "course": 2,
              "interest_ids": [tags["DEVOPS"]], "preferred_types": ["learning"]}
    for invalid in ({"university_id": other["id"]} | fields,
                    {"university_id": dstu["id"], "course": 2}):
        response = await client.put(API + "/profile/student", json=invalid, headers=student)
        assert response.status_code == 422
    saved = await client.put(API + "/profile/student", json=fields | {"university_id": dstu["id"]}, headers=student)
    assert saved.is_success
    profile = (await client.get(API + "/profile/me", headers=await login())).json()["profile"]
    assert profile["profile_complete"]
    assert profile["university"] == dstu["name"] and profile["study_group"] == group["name"]
    assert all(profile[key] == value for key, value in fields.items())

    legacy = flow_env["users"]["iot3"]
    response = await client.put(API + "/profile/student", json={"interest_ids": [tags["AI_DATA"]]}, headers=legacy)
    assert response.json()["profile"]["study_group_id"] is None
    assert (await client.get(API + "/opportunities", headers=legacy)).json()["profile_complete"]


@pytest.mark.asyncio
async def test_staff_report_and_recover_pending_import_without_fetching_history(flow_env, monkeypatch):
    client = flow_env["client"]
    staff, student = flow_env["staff"], flow_env["users"]["iot3"]
    route = API + "/ingest/sources/sync"
    status = API + "/staff/opportunities/status"
    process = API + "/ingest/process-pending?include_ids=true"
    deadline = deadline_in(3)
    link = "https://example.org/hackathon"
    message_id = 101

    async def fetch(channel, limit):
        if channel == "dstu_live":
            return [TelegramMessage(channel, message_id,
                f"Онлайн-хакатон. Регистрация открыта. Заявки до {deadline:%Y-%m-%d}.",
                datetime.now(timezone.utc), (link,))]
        return [TelegramMessage(channel, 202, "Объявление требует проверки.",
                                datetime.now(timezone.utc), (link,))]

    async def timepad(limit, event_ids):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(catalog_ingest, "fetch_channel_messages", fetch)
    monkeypatch.setattr(catalog_ingest, "fetch_timepad", timepad)
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")
    for method, endpoint in (("POST", route), ("GET", status), ("POST", process)):
        assert (await client.request(method, endpoint, headers=student, json={})).status_code == 403

    report = (await client.post(route, headers=staff, json={})).json()
    published_id, = report["dstu_live"]["raw_ids"]
    draft_id, = report["rndtechevents"]["raw_ids"]
    assert report["timepad"]["status"] == "error"
    assert report["dstu_live"]["inserted"] == report["rndtechevents"]["inserted"] == 1
    query = status + f"?raw_id={published_id}"
    limited = (await client.get(query, headers=staff)).json()
    assert not limited["classifier_enabled"] and limited["pending"] == 2
    waiting, = limited["items"]
    assert waiting["id"] == published_id and not waiting["active"]
    assert waiting["publication_reasons"] == ["awaiting_classification"]
    assert "original" not in waiting and "raw_text" not in waiting
    assert (await client.get(status, headers=staff)).json()["items"] == []
    assert (await client.post(process, headers=staff)).status_code == 503

    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-only")
    flow_env["provider"].result = valid_result(
        target_audience={"faculty": [], "program": [], "course": [], "group": []},
        opportunity={"type": "hackathon", "title": "Хакатон", "summary": "Онлайн-хакатон",
                     "kind": "open_call", "format": "online", "topics": ["AI_DATA"],
                     "deadline": deadline.isoformat(), "action_url": link},
    )
    response = await client.post(process, headers=staff)
    assert response.json() == {"queued": 2, "raw_ids": [published_id, draft_id]}
    rows = (await client.get(query + f"&raw_id={draft_id}", headers=staff)).json()
    assert rows["classifier_enabled"] and rows["pending"] == 0
    approved, draft = rows["items"]
    assert approved["active"] and approved["publication_status"] == "published"
    assert draft["publication_status"] == "draft" and not draft["active"]
    assert "deadline_unconfirmed" in draft["publication_reasons"]
    feed = (await client.get(API + "/opportunities?view=all", headers=student)).json()
    assert [item["id"] for item in feed["items"]] == [published_id]

    again = (await client.post(route, headers=staff, json={})).json()
    assert again["dstu_live"]["duplicates"] == again["rndtechevents"]["duplicates"] == 1
    assert again["dstu_live"]["raw_ids"] == [published_id]
    assert again["rndtechevents"]["raw_ids"] == [draft_id]

    # A new sync with NVIDIA configured publishes without using the pending retry endpoint.
    message_id = 102
    link = "https://example.org/another-hackathon"
    flow_env["provider"].result = valid_result(
        target_audience={"faculty": [], "program": [], "course": [], "group": []},
        opportunity={"type": "hackathon", "title": "Новый хакатон", "summary": "Онлайн-хакатон",
                     "kind": "open_call", "format": "online", "topics": ["AI_DATA"],
                     "deadline": deadline.isoformat(), "action_url": link},
    )
    synced = (await client.post(route, headers=staff, json={})).json()
    new_id, = synced["dstu_live"]["raw_ids"]
    assert synced["dstu_live"]["inserted"] == 1 and new_id != published_id
    row, = (await client.get(status + f"?raw_id={new_id}", headers=staff)).json()["items"]
    assert row["active"] and row["publication_status"] == "published"
    feed = (await client.get(API + "/opportunities?view=all", headers=student)).json()
    assert new_id in {item["id"] for item in feed["items"]}
