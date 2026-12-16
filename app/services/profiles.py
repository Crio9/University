from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.profile import StaffProfile, StudentProfile, TeacherProfile
from app.models.student_interest import student_interests
from app.models.university import Faculty, StudyProgram
from app.models.user import User
from app.models.dictionaries import Tag
from app.services.university import load_group, load_profile, student_context
from app.schemas.opportunity import OPPORTUNITY_TOPICS
from app.schemas.profile import (
    StaffProfileUpdate,
    StudentProfileUpdate,
    TeacherProfileUpdate,
)


def opportunity_profile_complete(course, topics) -> bool:
    return course is not None and not OPPORTUNITY_TOPICS.isdisjoint(topics)


async def student_preferences(db, user_id):
    profile = await db.get(StudentProfile, user_id)
    topics = set(await db.scalars(select(Tag.code).join(student_interests, student_interests.c.tag_id == Tag.id)
                                  .where(student_interests.c.student_id == user_id)))
    return profile, topics


async def read_profile(db: AsyncSession, current_user: User) -> dict:
    profile_data = {}
    if current_user.role == "student":
        st = await load_profile(db, current_user.id)
        context = student_context(st) if st is not None else None
        interests = (await db.execute(
            select(Tag.id, Tag.code).join(student_interests)
            .where(student_interests.c.student_id == current_user.id).order_by(Tag.id)
        )).all()
        profile_data = {
            "university": context.university if context else None,
            "faculty": context.faculty if context else None,
            "course": context.course if context else None,
            "study_group": context.group if context else None,
            "study_program": context.program if context else None,
            "study_group_id": st.study_group_id if st else None,
            "interest_ids": [tag_id for tag_id, _ in interests],
            "profile_complete": opportunity_profile_complete(
                st.course if st else None, (code for _, code in interests)
            ),
            "study_program_id": st.catalog_program_id if st else None,
            "preferred_types": (st.preferred_types or []) if st else [],
            "preferred_job_levels": (st.preferred_job_levels or []) if st else [],
            "faculty_id": (await db.get(StudyProgram, st.catalog_program_id)).faculty_id if st and st.catalog_program_id else None,
        }
    elif current_user.role == "teacher":
        res = await db.execute(
            select(TeacherProfile).where(TeacherProfile.user_id == current_user.id)
        )
        tp = res.scalar_one_or_none()
        profile_data = {
            "department": tp.department if tp else None,
            "academic_title": tp.academic_title if tp else None,
            "office": tp.office if tp else None,
        }
    elif current_user.role == "staff":
        res = await db.execute(
            select(StaffProfile).where(StaffProfile.user_id == current_user.id)
        )
        sp = res.scalar_one_or_none()
        profile_data = {
            "department": sp.department if sp else None,
            "position": sp.position if sp else None,
        }

    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "profile": profile_data,
    }


async def update_student_profile(
    db: AsyncSession, current_user: User, data: StudentProfileUpdate
) -> dict:
    if current_user.role != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only students can update this profile",
        )

    # Serialize concurrent updates, including creation for older accounts.
    await db.scalar(select(User.id).where(User.id == current_user.id).with_for_update())
    profile = await db.get(StudentProfile, current_user.id)
    if profile is None:
        profile = StudentProfile(user_id=current_user.id)
        db.add(profile)

    ids = set(data.interest_ids)
    valid_ids = set(await db.scalars(select(Tag.id).where(Tag.id.in_(ids))))
    if ids != valid_ids:
        raise HTTPException(422, "Unknown interest")
    if "preferred_types" in data.model_fields_set:
        profile.preferred_types = list(dict.fromkeys(data.preferred_types))
    if "preferred_job_levels" in data.model_fields_set:
        profile.preferred_job_levels = list(dict.fromkeys(data.preferred_job_levels))
    if data.study_program_id:
        program = await db.scalar(select(StudyProgram).where(StudyProgram.id == data.study_program_id)
                                  .options(selectinload(StudyProgram.faculty).selectinload(Faculty.university)))
        if not program or program.faculty_id != data.faculty_id or program.faculty.university.code != "DSTU":
            raise HTTPException(422, "Select a program of the specified DSTU faculty")
        profile.catalog_program_id = program.id
        profile.study_group_id = profile.study_group = None
        profile.university = program.faculty.university.name
        profile.faculty, profile.study_program = program.faculty.name, program.name
    elif data.study_group_id is not None:
        profile.catalog_program_id = None
        group = await load_group(db, data.study_group_id)
        if group is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unknown study group",
            )
        if data.university_id is not None and group.university.id != data.university_id:
            raise HTTPException(422, "Select a group in the specified university")
        profile.study_group_id = group.id
        program = group.program
        profile.university = program.faculty.university.name
        profile.faculty = program.faculty.name
        profile.study_program = program.name
        profile.study_group = group.name
    if "course" in data.model_fields_set:
        profile.course = data.course

    if "interest_ids" in data.model_fields_set:
        await db.execute(
            delete(student_interests).where(student_interests.c.student_id == current_user.id)
        )
        if ids:
            await db.execute(student_interests.insert(), [
                {"student_id": current_user.id, "tag_id": tag_id} for tag_id in sorted(ids)
            ])

    await db.flush()
    db.expire(profile)
    saved = (await read_profile(db, current_user))["profile"]
    await db.commit()
    return {
        "message": "Student profile updated",
        "profile": saved,
    }


async def update_teacher_profile(
    db: AsyncSession, current_user: User, data: TeacherProfileUpdate
) -> dict:
    if current_user.role != "teacher":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only teachers can update this profile",
        )

    res = await db.execute(
        select(TeacherProfile).where(TeacherProfile.user_id == current_user.id)
    )
    profile = res.scalar_one_or_none()
    if profile is None:
        profile = TeacherProfile(user_id=current_user.id)
        db.add(profile)

    profile.department = data.department
    profile.academic_title = data.academic_title
    profile.office = data.office

    await db.commit()
    await db.refresh(profile)

    return {
        "message": "Teacher profile updated",
        "profile": {
            "department": profile.department,
            "academic_title": profile.academic_title,
            "office": profile.office,
        },
    }


async def update_staff_profile(
    db: AsyncSession, current_user: User, data: StaffProfileUpdate
) -> dict:
    if current_user.role != "staff":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only staff can update this profile",
        )

    res = await db.execute(
        select(StaffProfile).where(StaffProfile.user_id == current_user.id)
    )
    profile = res.scalar_one_or_none()
    if profile is None:
        profile = StaffProfile(user_id=current_user.id)
        db.add(profile)

    profile.department = data.department
    profile.position = data.position

    await db.commit()
    await db.refresh(profile)

    return {
        "message": "Staff profile updated",
        "profile": {
            "department": profile.department,
            "position": profile.position,
        },
    }
