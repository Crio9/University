from pydantic import BaseModel, Field

from app.schemas.opportunity import JobLevel, OpportunityType


class Answers(BaseModel):
    goal: str = Field(default="", max_length=500)
    experience: str = Field(default="", max_length=500)


class StudentProfileUpdate(Answers):
    course: int | None = Field(default=None, ge=1, le=6)
    interest_ids: list[int] = Field(default_factory=list, max_length=50)
    preferred_types: list[OpportunityType] = Field(default_factory=list, max_length=6)
    preferred_job_levels: list[JobLevel] = Field(default_factory=list, max_length=5)
