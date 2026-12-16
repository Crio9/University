import asyncio

from sqlalchemy import select

from app.core.security import hash_password
from app.db.database import AsyncSessionLocal, engine
from app.models.dictionaries import Tag
from app.models.profile import StaffProfile, StudentProfile, TeacherProfile
from app.models.student_interest import student_interests
from app.models.user import User
from app.models.university import StudyGroup
from app.services.dictionaries import sync_reference_data
from app.services.university import sync_university_structure


async def seed_data():
    async with AsyncSessionLocal() as db:
        # Reconcile the canonical vocabulary (idempotent; reuses legacy rows).
        await sync_reference_data(db)
        # Canonical university structure (managed seed/import, FR-1.10).
        await sync_university_structure(db)
        await db.flush()

        # Use an existing canonical group; never invent a numeric group ID.
        demo_group = await db.scalar(
            select(StudyGroup).where(StudyGroup.code == "IVT-21")
        )
        if demo_group is None:
            raise RuntimeError("Canonical demo group IVT-21 was not seeded")

        tags_res = await db.execute(select(Tag))
        tags = {tag.code: tag for tag in tags_res.scalars().all() if tag.code}

        users_data = [
            {
                "email": "student@uni.test",
                "full_name": "Иван Студентов",
                "role": "student",
                "password": "password123",
            },
            {
                "email": "teacher@uni.test",
                "full_name": "Петр Преподавателев",
                "role": "teacher",
                "password": "password123",
            },
            {
                "email": "staff@uni.test",
                "full_name": "Анна Сотрудникова",
                "role": "staff",
                "password": "password123",
            },
        ]

        for udata in users_data:
            res = await db.execute(select(User).where(User.email == udata["email"]))
            user = res.scalar_one_or_none()
            if not user:
                user = User(
                    email=udata["email"],
                    full_name=udata["full_name"],
                    role=udata["role"],
                    password_hash=hash_password(udata["password"]),
                )
                db.add(user)
                await db.flush()
                if user.role == "student":
                    db.add(
                        StudentProfile(
                            user_id=user.id,
                            study_group_id=demo_group.id,
                            university="Донской государственный технический университет",
                            faculty="ФИТ",
                            course=2,
                            study_group="ИВТ-21",
                            study_program="ПМИ",
                        )
                    )
                    await db.flush()
                    await db.execute(
                        student_interests.insert().values(
                            [
                                {"student_id": user.id, "tag_id": tags["SCIENCE"].id},
                                {"student_id": user.id, "tag_id": tags["CAREER"].id},
                            ]
                        )
                    )
                elif user.role == "teacher":
                    db.add(
                        TeacherProfile(
                            user_id=user.id,
                            department="Кафедра ВТ",
                            academic_title="Доцент",
                            office="301-А",
                        )
                    )
                elif user.role == "staff":
                    db.add(
                        StaffProfile(
                            user_id=user.id,
                            department="Деканат",
                            position="Инспектор",
                        )
                    )
            # Re-running seed also fixes the old unlinked demo student.
            # Never overwrite a canonical group already chosen manually.
            if udata["role"] == "student" and user.role == "student":
                profile = await db.get(StudentProfile, user.id)
                if profile is None:
                    profile = StudentProfile(user_id=user.id)
                    db.add(profile)
                if profile.study_group_id is None:
                    profile.study_group_id = demo_group.id
                    profile.university = "Донской государственный технический университет"
                    profile.faculty = "ФИТ"
                    profile.study_program = "ПМИ"
                    profile.study_group = "ИВТ-21"
                    profile.course = profile.course or 2

        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed_data())
