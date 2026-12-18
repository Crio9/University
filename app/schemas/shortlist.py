from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.student_sources import StudentSource


class CollectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[StudentSource] = Field(min_length=1, max_length=3)
    retry: bool = False

    @model_validator(mode="after")
    def validate_sources(self):
        self.sources = list({source.username: source for source in self.sources}.values())
        return self
