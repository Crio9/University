"""Read and replace the prepared catalog snapshot in PostgreSQL."""

from pydantic import AwareDatetime, BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.prepared_catalog import PreparedCatalog
from app.services.student_opportunities import StudentOpportunity

CATALOG_ID = 1
PREPARED_RUN_TOKEN = "prepared-catalog"


class CatalogSnapshot(BaseModel):
    prepared_at: AwareDatetime
    candidates: list[StudentOpportunity]
    report: list[dict]


async def save_prepared_catalog(db: AsyncSession, snapshot: CatalogSnapshot) -> None:
    data = snapshot.model_dump(mode="json", exclude={"prepared_at"})
    statement = insert(PreparedCatalog).values(id=CATALOG_ID, prepared_at=snapshot.prepared_at, **data)
    await db.execute(statement.on_conflict_do_update(
        index_elements=[PreparedCatalog.id],
        set_={
            "prepared_at": statement.excluded.prepared_at,
            "candidates": statement.excluded.candidates,
            "report": statement.excluded.report,
        },
        where=PreparedCatalog.prepared_at <= statement.excluded.prepared_at,
    ))
