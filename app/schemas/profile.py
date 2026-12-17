from pydantic import BaseModel, Field

from app.schemas.opportunity import JobLevel, OpportunityType


class StudentProfileUpdate(BaseModel):
    course: int | None = Field(default=None, ge=1, le=6)
    interest_ids: list[int] = Field(default_factory=list, max_length=6)
    preferred_types: list[OpportunityType] = Field(default_factory=list, max_length=6)
    preferred_job_levels: list[JobLevel] = Field(default_factory=list, max_length=5)
