"""Reviewed opportunities use the source ID as their stable public ID."""
from datetime import datetime, timezone, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.dependencies.auth import require_roles
from app.models import RawContent, StudentProfile, Tag
from app.models.student_interest import student_interests
from app.schemas.opportunity import OpportunityFields, ReviewedOpportunity, OpportunityType
from app.services.announcement_identity import announcement_key, event_key
from app.services import classification
from app.services.processing import awaiting_classification
from app.services.profiles import opportunity_profile_complete
from app.services.publication import active, automatic_publication_reasons, publication_error
from app.services.telegram_source import clean_channel

router = APIRouter(tags=["opportunities"])
staff = Depends(require_roles("staff", "admin"))
student = Depends(require_roles("student"))


def draft(raw):
    data = raw.opportunity_review
    if data is None:
        # Invalid provider payloads remain inspectable and editable by staff.
        proposal = (raw.ai_result or {}).get("opportunity")
        try:
            fields = OpportunityFields.model_validate(proposal or {})
            return ReviewedOpportunity.model_validate(fields.model_dump())
        except ValidationError:
            return ReviewedOpportunity()
    return ReviewedOpportunity.model_validate(data)


def serialize(raw, card, reasons):
    return dict(card.model_dump(mode="json"), id=raw.id, source_url=raw.source_url,
                source_published_at=raw.source_published_at, match_reasons=reasons)


def draft_reasons(raw, card):
    if card.status != "draft":
        return []
    if raw.status == "failed":
        return ["classification_failed"]
    if raw.status == "pending" and raw.opportunity_review is None:
        return ["awaiting_classification"]
    if not card.type:
        return ["not_an_open_opportunity"]
    return automatic_publication_reasons(raw, card) or ["editorial_review_required"]


@router.get("/staff/opportunities")
async def review_queue(_=staff, db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(RawContent).order_by(RawContent.id.desc()))
    result = []
    for raw in rows:
        card = draft(raw)
        result.append(dict(serialize(raw, card, []), original=raw.raw_text,
                           metadata=raw.ingest_metadata, processing_status=raw.status,
                           processing_error=raw.processing_error, publication_reasons=draft_reasons(raw, card),
                           announcement_key=announcement_key(raw)))
    return result


@router.get("/staff/opportunities/status")
async def import_status(
    raw_id: Annotated[list[int] | None, Query(max_length=100)] = None,
    _=staff,
    db: AsyncSession = Depends(get_db),
):
    """Return processing and publication state for the requested imports only."""
    items = []
    if raw_id:
        now = datetime.now(timezone.utc)
        rows = await db.scalars(select(RawContent).where(RawContent.id.in_(raw_id)).order_by(RawContent.id))
        for raw in rows:
            card = draft(raw)
            items.append({
                "id": raw.id,
                "title": card.title or (raw.ingest_metadata or {}).get("title") or raw.raw_text.strip()[:120],
                "source_url": raw.source_url,
                "processing_status": raw.status,
                "publication_status": card.status,
                "active": raw.opportunity_review is not None and active(card, now),
                "publication_reasons": draft_reasons(raw, card),
            })
    pending = await db.scalar(select(func.count()).select_from(RawContent).where(*awaiting_classification()))
    return {"classifier_enabled": classification.get_classifier() is not None, "pending": pending, "items": items}


@router.patch("/staff/opportunities/{raw_id}")
async def review(raw_id: int, changes: dict, _=staff, db: AsyncSession = Depends(get_db)):
    raw = await db.scalar(select(RawContent).where(RawContent.id == raw_id).with_for_update())
    if raw is None:
        raise HTTPException(404, "Source not found")
    try:
        card = ReviewedOpportunity.model_validate(draft(raw).model_dump() | changes)
    except ValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    if card.status == "published":
        error = publication_error(card, raw.source_url)
        if error:
            raise HTTPException(422, error)
    raw.opportunity_review = card.model_dump(mode="json")
    raw.opportunity_edited = True
    await db.commit()
    return serialize(raw, card, [])


def match(card, profile, topics):
    if card.courses and profile.course not in card.courses:
        return None
    overlap = sorted(set(card.topics) & topics)
    preferred = card.type in (profile.preferred_types or [])
    reasons = [f"По интересу {topic}" for topic in overlap]
    if preferred:
        reasons.append("Вы выбрали этот тип возможности")
    if card.faculties or card.programs:
        reasons.append("Уточните условия участия")
    return 2 * len(overlap) + int(preferred), reasons


async def active_records(db, now, *source_filters):
    rows = await db.scalars(
        select(RawContent).where(RawContent.opportunity_review.is_not(None), *source_filters)
    )
    records = {}
    for raw in rows:
        card = draft(raw)
        if not active(card, now):
            continue
        key = announcement_key(raw) or raw.id
        rank = (not bool(event_key(raw.source_url)), raw.opportunity_edited is not True, raw.id)
        if key not in records or rank < records[key][0]:
            records[key] = (rank, raw, card)
    return records


async def student_preferences(db, user_id):
    profile = await db.get(StudentProfile, user_id)
    topics = set(await db.scalars(select(Tag.code).join(student_interests, student_interests.c.tag_id == Tag.id)
                                  .where(student_interests.c.student_id == user_id)))
    return profile, topics


@router.get("/opportunities")
async def catalog(view: Literal["personalized", "all"] = "personalized", type: OpportunityType | None = None,
                  limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
                  user=student, db: AsyncSession = Depends(get_db)):
    profile, topics = await student_preferences(db, user.id)
    complete = profile is not None and opportunity_profile_complete(profile.course, topics)
    now = datetime.now(timezone.utc)
    ranked = []
    if view == "all" or complete:
        for _, raw, card in (await active_records(db, now)).values():
            if type and type != card.type:
                continue
            matched = match(card, profile, topics) if view == "personalized" else (0, [])
            if matched is None:
                continue
            score, reasons = matched
            urgent = card.deadline and card.deadline <= now + timedelta(days=7)
            stamp = raw.source_published_at or raw.created_at
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            key = (-score, card.deadline.timestamp() if urgent else float("inf"), -stamp.timestamp(), raw.id)
            ranked.append((key, serialize(raw, card, reasons)))
    ranked.sort(key=lambda pair: pair[0])
    return {"profile_complete": complete, "items": [item for _, item in ranked[offset:offset + limit]]}


@router.get("/opportunities/{raw_id}")
async def detail(raw_id: int, _=student, db: AsyncSession = Depends(get_db)):
    raw = await db.get(RawContent, raw_id)
    if raw is None or raw.opportunity_review is None:
        raise HTTPException(404, "Opportunity unavailable")
    card = draft(raw)
    now = datetime.now(timezone.utc)
    if not active(card, now):
        raise HTTPException(404, "Opportunity unavailable")
    if key := announcement_key(raw):
        _, raw, card = (await active_records(db, now))[key]
    return serialize(raw, card, [])


@router.get("/student/shortlist")
async def shortlist(
    telegram: Annotated[list[str], Query(min_length=1, max_length=3)],
    user=student,
    db: AsyncSession = Depends(get_db),
):
    try:
        channels = sorted({clean_channel(value) for value in telegram})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    profile, topics = await student_preferences(db, user.id)
    if profile is None or not opportunity_profile_complete(profile.course, topics):
        return {"profile_complete": False, "items": []}

    records = await active_records(
        db,
        datetime.now(timezone.utc),
        RawContent.source_type == "telegram",
        or_(*(RawContent.external_id.startswith(f"{channel}:", autoescape=True) for channel in channels)),
    )
    ranked = []
    for _, raw, card in records.values():
        if card.kind not in ("open_call", "announcement") or not raw.source_url:
            continue
        if not (card.action_url or card.contact or card.instructions_in_source):
            continue
        if not topics.intersection(card.topics):
            continue
        matched = match(card, profile, topics)
        if matched is None:
            continue
        score, reasons = matched
        deadline = card.deadline.timestamp() if card.deadline else float("inf")
        published = raw.source_published_at or raw.created_at
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        ranked.append(((-score, deadline, -published.timestamp(), raw.id), serialize(raw, card, reasons)))

    ranked.sort(key=lambda result: result[0])
    return {"profile_complete": True, "items": [item for _, item in ranked[:3]]}
