"""Ensure the six onboarding tags and optionally create a local demo login."""

import argparse
import asyncio
import json
import sys

from sqlalchemy import select, text

from app.core.config import settings
from app.core.security import hash_password
from app.db.database import AsyncSessionLocal, engine
from app.models import StudentProfile, Tag, User, student_interests
from app.schemas.auth import LoginRequest

TAGS = {
    "BACKEND": "Backend",
    "FRONTEND": "Frontend",
    "AI_DATA": "AI/Data",
    "SECURITY": "Информационная безопасность",
    "DEVOPS": "DevOps",
    "RESEARCH": "Исследования",
}


async def prepare(credentials: LoginRequest | None = None):
    async with AsyncSessionLocal.begin() as db:
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(text("SELECT pg_advisory_xact_lock(220618001)"))
        tags = {}
        for code, name in TAGS.items():
            tag = await db.scalar(select(Tag).where(Tag.code == code))
            if tag is None:
                tag = await db.scalar(select(Tag).where(Tag.name == name))
                if tag is None:
                    tag = Tag(name=name)
                    db.add(tag)
                tag.code = code
            tags[code] = tag
        if credentials:
            email = credentials.email.lower()
            user = await db.scalar(select(User).where(User.email == email))
            if user is not None and user.role != "student":
                raise RuntimeError("Роль существующего аккаунта не совпадает с ролью демо-студента")
            if user is None:
                user = User(email=email, role="student", full_name="Демо-студент",
                            password_hash=hash_password(credentials.password))
                db.add(user)
                await db.flush()
                db.add(StudentProfile(user_id=user.id, course=2))
                await db.flush()
                await db.execute(student_interests.insert().values(student_id=user.id, tag_id=tags["AI_DATA"].id))
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accounts-stdin", action="store_true")
    credentials = None
    if parser.parse_args().accounts_stdin:
        if not settings.STUDENT_DEMO:
            raise SystemExit("Демо-аккаунт доступен только при STUDENT_DEMO=true.")
        try:
            credentials = LoginRequest.model_validate(json.load(sys.stdin)["student"])
        except (ValueError, KeyError, TypeError):
            raise SystemExit("Не удалось прочитать данные демо-студента.") from None
    asyncio.run(prepare(credentials))
