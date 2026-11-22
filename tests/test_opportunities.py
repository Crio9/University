from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import select

from app.models import RawContent, Tag
from tests.test_sprint2_flow import flow_env
from tests.test_ai_classification import valid_result


@pytest.mark.asyncio
async def test_three_profiles_and_publication(flow_env):
    env = flow_env
    client, staff = env["client"], env["staff"]
    path = "/api/v1"
    topics = ["BACKEND", "AI_DATA", "DEVOPS"]
    types = ["learning", "hackathon", "event"]
    users = [env["users"][key] for key in ("iot3", "fit3", "law3")]
    async with env["Session"]() as db:
        ids = dict((await db.execute(select(Tag.code, Tag.id))).all())
    cards = []
    for i, (topic, kind, token) in enumerate(zip(topics, types, users)):
        profile = {"interest_ids": [ids[topic]], "course": 3, "preferred_types": [kind]}
        assert (await client.put(path + "/profile/student", headers=token, json=profile)).status_code == 200
        saved = (await client.get(path + "/profile/me", headers=token)).json()["profile"]
        assert saved["profile_complete"]
        assert saved["study_program_id"] is None and saved["study_group_id"] is None
        proposal = dict(title=topic, summary="Workshop", type=kind, topics=[topic],
                        format="online", kind="open_call", deadline=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat())
        env["provider"].result = valid_result(opportunity=proposal)
        body = {"source_type":"web","source_url":f"https://example.org/{i}","raw_text":topic}
        raw = (await client.post(path + "/ingest/raw", headers=staff, json=body)).json()
        key = raw["id"]
        assert raw["status"] == "processed"
        assert (await client.post(path + "/ingest/raw", headers=staff, json=body)).json()["id"] == key
        route = path + f"/staff/opportunities/{key}"
        assert (await client.get(path + f"/opportunities/{key}",headers=token)).status_code == 404
        patch = {"instructions_in_source":True, "status":"published"}
        assert (await client.patch(route, headers=token,json=patch)).status_code == 403
        assert (await client.patch(route, headers=staff,json=patch)).status_code == 200
        cards.append(key)
    for token, key in zip(users, cards):
        result = (await client.get(path + "/opportunities", headers=token)).json()
        assert result["profile_complete"] and result["items"][0]["id"] == key
        assert len(result["items"][0]["match_reasons"]) == 2
    assert len((await client.get(path + "/opportunities?view=all",headers=users[0])).json()["items"]) == 3
    # Changing only interests must reorder the existing material without a model call.
    calls = env["provider"].calls
    update = await client.put(path + "/profile/student", headers=users[0], json={"interest_ids": [ids["AI_DATA"]]})
    assert update.is_success
    assert update.json()["profile"]["preferred_types"] == ["learning"]
    assert update.json()["profile"]["course"] == 3
    assert (await client.get(path + "/opportunities", headers=users[0])).json()["items"][0]["id"] == cards[1]
    assert calls == env["provider"].calls
    route = path + f"/staff/opportunities/{cards[1]}"
    assert (await client.patch(route, headers=staff, json={"faculties": ["ФИТ"], "programs": ["ПМИ"]})).is_success
    restricted = (await client.get(path + "/opportunities", headers=users[0])).json()["items"][0]
    assert restricted["faculties"] == ["ФИТ"] and restricted["programs"] == ["ПМИ"]
    assert "Уточните условия участия" in restricted["match_reasons"]
    assert (await client.patch(route, headers=staff, json={"courses": [4]})).is_success
    feed = (await client.get(path + "/opportunities", headers=users[0])).json()["items"]
    assert cards[1] not in {row["id"] for row in feed}
    full_catalog = (await client.get(path + "/opportunities?view=all", headers=users[0])).json()["items"]
    assert next(row for row in full_catalog if row["id"] == cards[1])["courses"] == [4]
    assert (await client.patch(route, headers=staff, json={"status": "archived"})).is_success
    assert (await client.get(path + f"/opportunities/{cards[1]}", headers=users[0])).status_code == 404
    async with env["Session"].begin() as db:
        item = await db.get(RawContent, cards[0])
        item.opportunity_review = item.opportunity_review | {
            "deadline": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        }
    full_catalog = (await client.get(path + "/opportunities?view=all", headers=users[0])).json()["items"]
    assert [row["id"] for row in full_catalog] == [cards[2]]
