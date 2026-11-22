import asyncpg

from app.core.config import settings
from scripts import check_demo_db


def test_database_password_failure_reports_target_without_secrets(monkeypatch, capsys):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+asyncpg://uni:secret-marker@db/myuni")
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", "postgresql+psycopg2://uni:secret-marker@db/myuni")

    async def reject(dsn):
        assert dsn.drivername == "postgresql+asyncpg"
        raise asyncpg.InvalidPasswordError("secret-marker")

    monkeypatch.setattr(check_demo_db, "check_db", reject)
    assert check_demo_db.main("demo", "demo_postgres_data", "/demo/.env.demo") == 1
    output = capsys.readouterr().err
    assert "PostgreSQL отверг пароль приложения" in output
    assert "Проект: demo\nТом: demo_postgres_data\nФайл настроек: /demo/.env.demo" in output
    assert "secret-marker" not in output


def test_migration_credentials_must_match_application(monkeypatch, capsys):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql+asyncpg://uni:app@db/myuni")
    monkeypatch.setattr(settings, "ALEMBIC_DATABASE_URL", "postgresql+psycopg2://uni:other@db/myuni")

    async def unexpected(_):
        raise AssertionError("Mismatched DSNs must be detected before connecting")

    monkeypatch.setattr(check_demo_db, "check_db", unexpected)
    assert check_demo_db.main("demo", "demo_postgres_data", "/demo/.env.demo") == 1
    assert "совпадение подключений приложения и Alembic" in capsys.readouterr().err
