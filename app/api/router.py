from fastapi import APIRouter

from app.api.auth import router as auth_router
from app.api.daily_shortlist import router as daily_shortlist_router
from app.api.profiles import router as profiles_router
from app.api.dictionaries import router as dict_router

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth_router)
api_router.include_router(profiles_router)
api_router.include_router(dict_router)
api_router.include_router(daily_shortlist_router)
