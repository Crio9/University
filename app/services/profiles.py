"""Read and update the onboarding choices used by the shortlist."""

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dictionaries import Tag
from app.models.profile import StudentProfile
from app.models.student_interest import student_interests
from app.models.user import User
from app.schemas.opportunity import OPPORTUNITY_TOPICS
from app.schemas.profile import StudentProfileUpdate


def opportunity_profile_complete(course, topics) -> bool:
    return course is not None and not OPPORTUNITY_TOPICS.isdisjoint(topics)


def interest_query(user_id):
    return select(Tag.id, Tag.code).join(student_interests).where(
        student_interests.c.student_id == user_id, Tag.code.in_(OPPORTUNITY_TOPICS),
    ).order_by(Tag.id)


async def student_preferences(db: AsyncSession, user_id: int):
    profile = await db.get(StudentProfile, user_id)
    rows = (await db.execute(interest_query(user_id))).all()
    return profile, {code for _, code in rows}


async def read_profile(db: AsyncSession, user: User):
    data = None
    if user.role == "student":
        profile = await db.get(StudentProfile, user.id)
        interests = (await db.execute(interest_query(user.id))).all()
        data = {
            "goal": (profile.goal or "") if profile else "",
            "experience": (profile.experience or "") if profile else "",
            "course": profile.course if profile else None,
            "interest_ids": [tag_id for tag_id, _ in interests],
            "preferred_types": (profile.preferred_types or []) if profile else [],
            "preferred_job_levels": (profile.preferred_job_levels or []) if profile else [],
            "profile_complete": opportunity_profile_complete(
                profile.course if profile else None, (code for _, code in interests),
            ),
        }
    return {"role": user.role, "profile": data}


async def update_student_profile(db: AsyncSession, user: User, data: StudentProfileUpdate):
    await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    ids = set(data.interest_ids)
    known = set(await db.scalars(select(Tag.id).where(Tag.id.in_(ids), Tag.code.in_(OPPORTUNITY_TOPICS))))
    if ids != known:
        raise HTTPException(422, "Выберите интересы из списка")

    profile = await db.get(StudentProfile, user.id)
    if profile is None:
        profile = StudentProfile(user_id=user.id)
        db.add(profile)
    for key in ("goal", "experience"):
        if key in data.model_fields_set:
            setattr(profile, key, getattr(data, key).strip())
    profile.course = data.course
    profile.preferred_types = list(dict.fromkeys(data.preferred_types))
    profile.preferred_job_levels = list(dict.fromkeys(data.preferred_job_levels))
    await db.flush()
    await db.execute(delete(student_interests).where(student_interests.c.student_id == user.id))
    if ids:
        await db.execute(student_interests.insert(), [
            {"student_id": user.id, "tag_id": tag_id} for tag_id in sorted(ids)
        ])
    await db.commit()
    return await read_profile(db, user)
