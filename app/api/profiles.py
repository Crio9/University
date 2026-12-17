from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.dependencies.auth import get_current_user, require_roles
from app.models.user import User
from app.schemas.profile import StudentProfileUpdate
from app.services.profiles import read_profile, update_student_profile

router = APIRouter(prefix="/profile", tags=["profiles"])


@router.get("/me")
async def get_my_profile(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await read_profile(db, user)


@router.put("/student")
async def update_student(
    data: StudentProfileUpdate,
    user: User = Depends(require_roles("student")),
    db: AsyncSession = Depends(get_db),
):
    return await update_student_profile(db, user, data)
