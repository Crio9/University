from datetime import datetime

from sqlalchemy import JSON, DateTime, SmallInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PreparedCatalog(Base):
    """The current prepared student catalog, shared across API processes."""

    __tablename__ = "prepared_student_catalog"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    candidates: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    report: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
