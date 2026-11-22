"""Check the credentials used by the application and Alembic before setup."""
import asyncio
import sys

import asyncpg
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


async def check_db(url):
    dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    async with asyncio.timeout(8):
        connection = await asyncpg.connect(dsn)
        try:
            await connection.fetchval("SELECT 1")
        finally:
            await connection.close()


def main(project, volume, env_file):
    try:
        from app.core.config import settings

        app_url = make_url(settings.DATABASE_URL)
        migration_url = make_url(settings.ALEMBIC_DATABASE_URL)
        if app_url.set(drivername=migration_url.drivername) != migration_url:
            raise ValueError
        asyncio.run(check_db(app_url))
    except asyncpg.InvalidPasswordError:
        error = "PostgreSQL отверг пароль приложения. Проверьте POSTGRES_PASSWORD в исходном файле настроек этого тома."
    except asyncpg.InvalidCatalogNameError:
        error = "База из POSTGRES_DB отсутствует в подключённом томе."
    except (ArgumentError, ValueError):
        error = "Проверьте файл настроек приложения и совпадение подключений приложения и Alembic."
    except (asyncpg.PostgresError, OSError, TimeoutError):
        error = "Не удалось подключиться к PostgreSQL с учётными данными приложения."
    else:
        return 0
    print(f"MyUni: {error}\nПроект: {project}\nТом: {volume}\nФайл настроек: {env_file}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
