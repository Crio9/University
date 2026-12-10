from contextlib import asynccontextmanager
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.router import api_router
from app.core.config import settings
from app.db.database import engine
from app.services.telegram_history import telegram_history


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        yield
    finally:
        await telegram_history.close()


app = FastAPI(title=settings.APP_NAME, debug=settings.DEBUG, lifespan=lifespan)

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


web_root = repository / "frontend" / "dist"
if (web_root / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=web_root / "assets"), name="student-assets")


@app.get("/", include_in_schema=False)
async def student_app():
    index = web_root / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "Build the frontend with npm run build in frontend/."}, status_code=503)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


@app.get("/dgtu-logo.png", include_in_schema=False)
async def favicon():
    image = web_root / "dgtu-logo.png"
    if not image.is_file():
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return FileResponse(image)
