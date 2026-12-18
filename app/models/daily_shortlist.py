from datetime import date, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DailyShortlist(Base):
    __tablename__ = "daily_shortlists"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    run_token: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    demo: Mapped[bool]
    sources: Mapped[list[dict]] = mapped_column(JSON)
    report: Mapped[list[dict] | None] = mapped_column(JSON)
    raw_ids: Mapped[list[int]] = mapped_column(JSON)
    items: Mapped[list[dict] | None] = mapped_column(JSON)
