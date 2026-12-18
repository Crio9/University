from sqlalchemy import JSON, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StudentProfile(Base):
    __tablename__ = "student_profiles"
    __table_args__ = (
        CheckConstraint(
            "course IS NULL OR (course >= 1 AND course <= 6)",
            name="ck_student_profiles_course_range",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    preferred_types: Mapped[list | None] = mapped_column(JSON)
    preferred_job_levels: Mapped[list[str] | None] = mapped_column(JSON)
    goal: Mapped[str | None] = mapped_column(String(500))
    experience: Mapped[str | None] = mapped_column(String(500))
    course: Mapped[int | None] = mapped_column(Integer)
