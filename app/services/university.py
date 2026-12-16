"""Canonical university structure: seeding, resolution and matching helpers.

Invariants enforced here (and mirrored by migrations):

* ``University -> Faculty -> StudyProgram -> StudyGroup`` is the only source of
  truth for a student's university/faculty/program context. A linked
  ``StudentProfile.study_group_id`` determines all three.
* ``course`` stays an explicit ``StudentProfile`` field with the range ``1..6``;
  it is never derived from the group name.
* Changing a student profile never creates canonical entities.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.university import STRUCTURE, UniversitySpec
from app.models.profile import StudentProfile
from app.models.university import Faculty, StudyGroup, StudyProgram, University

COURSE_MIN = 1
COURSE_MAX = 6


def audience_key(value: str) -> str:
    """Normalize a canonical name/alias for comparisons (case and ``ё``)."""
    return " ".join(
        value.strip().casefold().replace("ё", "е").replace("_", " ").split()
    )


async def sync_university_structure(
    db: AsyncSession, structure: tuple[UniversitySpec, ...] = STRUCTURE
) -> None:
    """Insert missing canonical entities. Idempotent; never rewrites existing rows."""
    for university_spec in structure:
        university = await db.scalar(
            select(University).where(University.code == university_spec.code)
        )
        if university is None:
            university = University(
                code=university_spec.code, name=university_spec.name
            )
            db.add(university)
        for faculty_spec in university_spec.faculties:
            faculty = await db.scalar(
                select(Faculty).where(Faculty.code == faculty_spec.code)
            )
            if faculty is None:
                faculty = Faculty(
                    university=university,
                    code=faculty_spec.code,
                    name=faculty_spec.name,
                )
                db.add(faculty)
            for program_spec in faculty_spec.programs:
                program = await db.scalar(
                    select(StudyProgram).where(StudyProgram.code == program_spec.code)
                )
                if program is None:
                    program = StudyProgram(
                        faculty=faculty,
                        code=program_spec.code,
                        name=program_spec.name,
                    )
                    db.add(program)
                for group_spec in program_spec.groups:
                    group = await db.scalar(
                        select(StudyGroup).where(StudyGroup.code == group_spec.code)
                    )
                    if group is None:
                        db.add(
                            StudyGroup(
                                program=program,
                                code=group_spec.code,
                                name=group_spec.name,
                            )
                        )
        await db.flush()


def context_from_group(group: StudyGroup) -> dict:
    """Return canonical labels for known group codes; otherwise use DB labels.

    The historical 0004_university migration seeded some display names which
    differ from current STRUCTURE. Do not rewrite an applied migration here:
    project known codes to one consistent name until a separate data migration.
    """
    program = group.program
    faculty = program.faculty
    university = faculty.university
    for uni_spec in STRUCTURE:
        if uni_spec.code != university.code:
            continue
        for faculty_spec in uni_spec.faculties:
            if faculty_spec.code != faculty.code:
                continue
            for program_spec in faculty_spec.programs:
                if program_spec.code != program.code:
                    continue
                for group_spec in program_spec.groups:
                    if group_spec.code == group.code:
                        return {
                            "university": uni_spec.name,
                            "faculty": faculty_spec.name,
                            "study_program": program_spec.name,
                            "study_group": group_spec.name,
                        }
    return {
        "university": university.name,
        "faculty": faculty.name,
        "study_program": program.name,
        "study_group": group.name,
    }


@dataclass(frozen=True)
class StudentContext:
    """Effective university context used by the feed."""

    university: str | None
    faculty: str | None
    program: str | None
    group: str | None
    course: int | None


def student_context(profile: StudentProfile) -> StudentContext:
    """Resolve the student's context: the canonical group wins over legacy text.

    Legacy text (``university``/``faculty``/``study_program``/``study_group``)
    remains readable for profiles that were not (yet) linked to a canonical
    group, so Sprint 2 targeting keeps working after the migration.
    """
    if profile.study_group_id is not None:
        if profile.group_entity is None:
            raise ValueError("StudentProfile has study_group_id but no loaded StudyGroup")
        derived = context_from_group(profile.group_entity)
        return StudentContext(
            university=derived["university"],
            faculty=derived["faculty"],
            program=derived["study_program"],
            group=derived["study_group"],
            course=profile.course,
        )
    return StudentContext(
        university=profile.university,
        faculty=profile.faculty,
        program=profile.study_program,
        group=profile.study_group,
        course=profile.course,
    )


async def load_profile(db: AsyncSession, user_id: int) -> StudentProfile | None:
    """Load a student profile with its full canonical chain in one query."""
    return await db.scalar(
        select(StudentProfile)
        .where(StudentProfile.user_id == user_id)
        .options(
            selectinload(StudentProfile.group_entity)
            .selectinload(StudyGroup.program)
            .selectinload(StudyProgram.faculty)
            .selectinload(Faculty.university)
        )
    )


async def load_group(db: AsyncSession, group_id: int) -> StudyGroup | None:
    return await db.scalar(
        select(StudyGroup)
        .where(StudyGroup.id == group_id)
        .options(
            selectinload(StudyGroup.program)
            .selectinload(StudyProgram.faculty)
            .selectinload(Faculty.university)
        )
    )
