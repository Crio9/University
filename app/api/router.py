from fastapi import APIRouter

# Учетная запись и профиль
from app.api.auth import router as auth_router
from app.api.daily_shortlist import router as daily_shortlist_router
from app.api.profiles import router as profiles_router

# Каталог, публикации и справочные данные
from app.api.dictionaries import router as dict_router
from app.api.opportunities import router as opportunities_router
from app.api.posts import router as posts_router

# Импорт и редакционная обработка
from app.api.catalog_ingest import router as catalog_ingest_router
from app.api.ingest import router as ingest_router
from app.api.telegram_ingest import router as telegram_ingest_router, student_router as student_sources_router

# Сервисы для студентов и сотрудников
from app.api.appeals import router as appeals_router
from app.api.schedule import router as schedule_router

api_router = APIRouter(prefix="/api/v1")

# /auth/register и /auth/login: публичные регистрация и вход;
# веб-интерфейс вызывает оба endpoint.
api_router.include_router(auth_router)

# Профиль текущего пользователя и обновление профиля по роли.
# Веб-интерфейс вызывает GET /profile/me и PUT /profile/student;
# /teacher и /staff в текущем UI не вызываются.
api_router.include_router(profiles_router)

# Справочники без авторизации: UI использует /tags, но не вызывает
# /categories или /universities.
api_router.include_router(dict_router)

# /posts/feed, /saved, /{id}, /{id}/save и CRUD публикаций;
# текущий веб-интерфейс не вызывает endpoints этого роутера.
api_router.include_router(posts_router)

# Каталог возможностей для студентов и очередь/редактирование для staff.
# UI вызывает GET /opportunities и GET /staff/opportunities/status;
# очередь /staff/opportunities и PATCH редактирования UI не вызывает.
api_router.include_router(opportunities_router)

# Ручной импорт исходников и повторная обработка: все маршруты staff/admin.
# UI вызывает /ingest/process-pending; /raw и /raw/{id}/retry не вызывает.
api_router.include_router(ingest_router)

# Реестр источников, синхронизация и редакционный импорт (staff/admin).
# UI вызывает GET /ingest/sources и POST /ingest/sources/sync;
# POST /ingest/sources/editorial UI не вызывает.
api_router.include_router(catalog_ingest_router)

# Импорт из Telegram (staff/admin); endpoints /ingest/sync и /ingest/import
# текущий веб-интерфейс не вызывает.
api_router.include_router(telegram_ingest_router)
api_router.include_router(student_sources_router)
api_router.include_router(daily_shortlist_router)

# /schedule/me и /schedule/group — чтение расписания; POST/PATCH и
# /schedule/access/grant — управление по ролям. Текущий UI не вызывает.
api_router.include_router(schedule_router)

# /appeals — обращения студентов и очередь сотрудников; /me и /{id}
# показывают обращения, /{id}/status меняет статус. UI не вызывает.
# Скрытые legacy-пути /my и PATCH /{id} оставлены для совместимости.
api_router.include_router(appeals_router)
