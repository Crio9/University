from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.student_sources import StudentSource


class CollectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[StudentSource] = Field(default_factory=list, max_length=3)
    preset: Literal["default"] | None = None
    demo: bool = False
    retry: bool = False

    @model_validator(mode="after")
    def validate_sources(self):
        if sum((self.demo, bool(self.sources), self.preset is not None)) != 1:
            raise ValueError("Выберите готовый набор, свои источники или учебный пример")
        self.sources = list({source.username: source for source in self.sources}.values())
        return self
