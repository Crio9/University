from hashlib import sha256
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.router import api_router
from app.core.config import settings
from app.db.database import engine

app = FastAPI(title=settings.APP_NAME, debug=settings.DEBUG)

app.include_router(api_router)


@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "app": settings.APP_NAME}


repository = Path(__file__).resolve().parent.parent
alembic_config = Config(repository / "alembic.ini")
alembic_config.set_main_option("script_location", str(repository / "alembic"))
migration_heads = set(ScriptDirectory.from_config(alembic_config).get_heads())


@app.get("/ready", tags=["system"])
async def readiness():
    try:
        async with engine.connect() as connection:
            versions = await connection.scalars(text("SELECT version_num FROM alembic_version"))
            if set(versions) == migration_heads:
                return {"status": "ready"}
    except (SQLAlchemyError, OSError):
        pass
    return JSONResponse({"status": "not_ready"}, status_code=503)


web_root = Path(__file__).with_name("web")
app.mount("/assets", StaticFiles(directory=web_root), name="student-assets")
student_html = (web_root / "index.html").read_text(encoding="utf-8")
for asset in ("style.css", "app.js"):
    revision = sha256((web_root / asset).read_bytes()).hexdigest()[:12]
    student_html = student_html.replace(f'/assets/{asset}"', f'/assets/{asset}?v={revision}"')


@app.get("/", include_in_schema=False)
async def student_app():
    return HTMLResponse(student_html, headers={"Cache-Control": "no-cache"})
