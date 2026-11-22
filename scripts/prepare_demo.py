"""Install reference dictionaries, the starter catalog and optional demo accounts."""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.db.database import AsyncSessionLocal, engine
from app.models import RawContent, StaffProfile, StudentProfile, StudyGroup, Tag, User
from app.models.student_interest import student_interests
from app.schemas.auth import LoginRequest
from app.schemas.opportunity import ReviewedOpportunity
from app.schemas.raw_content import RawContentCreate
from app.services.dictionaries import sync_reference_data
from app.services.ingestion import ingest_raw_content
from app.services.publication import active, publication_error
from app.services.university import context_from_group, load_group, sync_university_structure


async def prepare_accounts(db: AsyncSession, accounts: dict[str, LoginRequest]):
    for role, full_name in (("student", "Демо-студент"), ("staff", "Демо-сотрудник")):
        credentials = accounts[role]
        existing_role = await db.scalar(select(User.role).where(User.email == credentials.email))
        if existing_role is not None:
            if existing_role != role:
                raise RuntimeError(f"Роль существующего аккаунта не совпадает с ролью демо-аккаунта {role}.")
            continue
        user = User(email=credentials.email, role=role, full_name=full_name,
                    password_hash=hash_password(credentials.password))
        db.add(user)
        await db.flush()
        if role == "staff":
            db.add(StaffProfile(user_id=user.id))
            continue
        group_id = await db.scalar(select(StudyGroup.id).where(StudyGroup.code == "IVT-21"))
        group = await load_group(db, group_id)
        tag_id = await db.scalar(select(Tag.id).where(Tag.code == "DEVOPS"))
        db.add(StudentProfile(user_id=user.id, course=2, study_group_id=group.id,
                              preferred_types=["learning"], **context_from_group(group)))
        await db.flush()
        await db.execute(student_interests.insert().values(student_id=user.id, tag_id=tag_id))


async def prepare(accounts: dict[str, LoginRequest] | None = None):
    entries = json.loads((Path(__file__).resolve().parents[1] / "examples" / "starter-catalog.json").read_text())
    async with AsyncSessionLocal.begin() as db:
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(text("SELECT pg_advisory_xact_lock(220618001)"))
        await sync_reference_data(db)
        await sync_university_structure(db)
        if accounts is not None:
            await prepare_accounts(db, accounts)
        for item in entries:
            card = ReviewedOpportunity.model_validate(item["card"])
            if not active(card, datetime.now(timezone.utc)):
                continue
            error = publication_error(card, item["source_url"])
            if error:
                raise ValueError(error)
            raw = await ingest_raw_content(db, RawContentCreate(
                source_type="curated", source_url=item["source_url"],
                raw_text=card.title + "\n" + card.summary,
                ingest_metadata={"entry_method": "editorial_summary", "checked_on": item["checked_on"]},
            ))
            raw = await db.scalar(select(RawContent).where(RawContent.id == raw.id).with_for_update()
                                  .execution_options(populate_existing=True))
            if raw.opportunity_review is None:
                raw.opportunity_review = card.model_dump(mode="json")
                raw.status = "processed"
                raw.processed_at = datetime.now(timezone.utc)
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accounts-stdin", action="store_true")
    accounts = None
    if parser.parse_args().accounts_stdin:
        if not settings.STUDENT_DEMO:
            raise SystemExit("Демо-аккаунты можно создать только при STUDENT_DEMO=true.")
        try:
            config = json.load(sys.stdin)
            accounts = {role: LoginRequest.model_validate(config[role]) for role in ("student", "staff")}
        except (ValueError, KeyError, TypeError):
            raise SystemExit("Не удалось прочитать данные для демо-аккаунтов.") from None
    asyncio.run(prepare(accounts))
