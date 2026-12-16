from app.core.dictionaries import CANONICAL_TAGS
import pytest
from sqlalchemy import func, select

from app.models import Category, RawContent, Tag
from app.services import classification
from tests.test_ai_classification import valid_result
from tests.test_ingest import env, _FakeClassifier  # noqa: F401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload,expected_status",
    [
        (valid_result(tags=["UNKNOWN_TAG"]), "needs_review"),
        (
            valid_result(
                target_audience={
                    "faculty": ["Несуществующий факультет"],
                    "program": [],
                    "course": [3],
                    "group": [],
                }
            ),
            "needs_review",
        ),
        (
            valid_result(
                target_audience={
                    "faculty": [],
                    "program": [],
                    "course": [],
                    "group": ["НЕИЗВЕСТНАЯ-31"],
                }
            ),
            "needs_review",
        ),
        (valid_result(summary=123), "failed"),
    ],
)
async def test_unclassified_sources_do_not_create_opportunities(
    env, monkeypatch, payload, expected_status
):
    monkeypatch.setattr(
        classification, "get_classifier", lambda: _FakeClassifier(payload)
    )
    r = await env["client"].post(
        "/api/v1/ingest/raw",
        headers=env["staff"],
        json={"source_type": "manual", "raw_text": "Проверка"},
    )
    assert r.status_code == 201
    assert r.json()["status"] == expected_status
    assert r.json()["processing_error"]
    async with env["Session"]() as db:
        assert (await db.scalar(select(func.count()).select_from(RawContent).where(RawContent.opportunity_review.is_not(None)))) == 0
        assert (await db.scalar(select(func.count()).select_from(Category))) == 5
        assert (await db.scalar(select(func.count()).select_from(Tag))) == len(CANONICAL_TAGS)


@pytest.mark.asyncio
async def test_retries_preserve_one_opportunity_and_all_metadata(env, monkeypatch):
    payload = valid_result(opportunity={
        "title": "Стажировка",
        "summary": "Для студентов",
        "type": "internship",
        "kind": "open_call",
        "courses": [2, 3],
    })
    calls = []

    class Provider:
        async def classify(self, raw):
            calls.append(raw.id)
            return payload

    monkeypatch.setattr(classification, "get_classifier", lambda: Provider())
    body = {"source_type": "manual", "external_id": "same", "raw_text": "Стажировка"}
    first = await env["client"].post(
        "/api/v1/ingest/raw", headers=env["staff"], json=body
    )
    raw_id = first.json()["id"]
    assert first.json()["status"] == "processed"
    for _ in range(2):
        r = await env["client"].post(
            f"/api/v1/ingest/raw/{raw_id}/retry", headers=env["staff"]
        )
        assert r.status_code == 200 and r.json()["status"] == "processed"
    again = await env["client"].post(
        "/api/v1/ingest/raw", headers=env["staff"], json=body
    )
    assert again.status_code == 201 and again.json()["id"] == raw_id
    assert calls == [raw_id]
    async with env["Session"]() as db:
        raw = await db.get(RawContent, raw_id)
        assert raw.ai_result == payload
        assert raw.opportunity_review["courses"] == [2, 3]
        assert raw.opportunity_review["type"] == "internship"


@pytest.mark.asyncio
async def test_provider_failure_is_saved_and_retry_recovers(env, monkeypatch):
    class Broken:
        async def classify(self, raw):
            raise TimeoutError("Provider unavailable")

    monkeypatch.setattr(classification, "get_classifier", lambda: Broken())
    r = await env["client"].post(
        "/api/v1/ingest/raw",
        headers=env["staff"],
        json={"source_type": "manual", "raw_text": "Text"},
    )
    assert r.json()["status"] == "failed"
    payload = valid_result(
        opportunity={"title": "Стажировка", "type": "internship", "kind": "open_call"}
    )
    monkeypatch.setattr(
        classification, "get_classifier", lambda: _FakeClassifier(payload)
    )
    retry = await env["client"].post(
        f"/api/v1/ingest/raw/{r.json()['id']}/retry", headers=env["staff"]
    )
    assert retry.json()["status"] == "processed"
    assert retry.json()["processing_error"] is None
