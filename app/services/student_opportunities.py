"""Card storage format and matching against a student's selected tags."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from pydantic import TypeAdapter

from app.services.topics import practical_tasks, fits_experience
from app.schemas.opportunity import JobLevel, OpportunityTopic, ReviewedOpportunity


def student_post_id(source_type: str, external_id: str | None, url: str | None) -> int:
    digest = sha256(f"{source_type}\0{external_id or url or ''}".encode()).digest()
    return (int.from_bytes(digest[:7], "big") >> 3) or 1


@dataclass(frozen=True)
class StudentOpportunity:
    # Matches snapshots already stored in prepared_student_catalog.
    id: int
    card: ReviewedOpportunity
    source_url: str | None
    published_at: datetime | None
    expires_at: datetime
    event_key: str | None = None
    job_levels: tuple[JobLevel, ...] = ()
    nvidia_topics: tuple[OpportunityTopic, ...] = ()
    ai_priority: int = 0


CANDIDATES = TypeAdapter(list[StudentOpportunity])


def pick_students_cards(candidates, profile, topics, now, *, excluded=None):
    ranked = []
    tasks = practical_tasks(profile.goal or "")
    levels = set(profile.preferred_job_levels or [])
    for candidate in candidates:
        card = candidate.card
        overlap = sorted(topics.intersection(card.topics))
        reason = None
        if candidate.expires_at < now:
            reason = "expired"
        elif card.courses and profile.course not in card.courses:
            reason = "course"
        elif not overlap:
            reason = "topics"
        elif profile.preferred_types and card.type not in profile.preferred_types:
            reason = "types"
        elif card.type == "junior_job" and levels and levels.isdisjoint(candidate.job_levels or ("unknown",)):
            reason = "levels"
        if reason:
            if excluded is not None:
                excluded.add(reason)
            continue

        preferred = card.type in (profile.preferred_types or [])
        reasons = [f"По интересу {topic}" for topic in overlap]
        if preferred:
            reasons.append("Вы выбрали этот тип возможности")
        score = 2 * len(overlap)
        if tasks & practical_tasks(card.summary):
            score += 3
            reasons.append("В программе есть практика по твоей цели")
        if fits_experience(profile.experience, card.conditions):
            score += 1
            reasons.append("Условия перекликаются с твоим опытом")
        deadline = card.deadline.timestamp() if card.deadline else float("inf")
        published = candidate.published_at.timestamp() if candidate.published_at else 0
        rank = (-score, -candidate.ai_priority, deadline, -published, candidate.id)
        item = card.model_dump(mode="json") | {
            "id": candidate.id,
            "source_url": candidate.source_url,
            "match_reasons": reasons,
            "job_levels": list(candidate.job_levels),
            "nvidia_topics": list(candidate.nvidia_topics),
        }
        ranked.append((rank, candidate.event_key or candidate.id, item))

    seen, picks = set(), []
    for _, key, item in sorted(ranked, key=lambda row: row[0]):
        if key in seen:
            continue
        seen.add(key)
        picks.append(item)
        if len(picks) == 3:
            break
    return picks
