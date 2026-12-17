from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.services.student_sources import (
    SourceUnavailable, StudentSource, telegram_export_payload, telegram_export_source,
)

MAX_TELEGRAM_EXPORT_BYTES = 8 * 1024 * 1024


class CollectionRequest(BaseModel):
    sources: list[StudentSource] = Field(default_factory=list, max_length=3)
    preset: Literal["default"] | None = None
    demo: bool = False
    retry: bool = False
    telegram_exports: dict[str, Annotated[str, Field(max_length=MAX_TELEGRAM_EXPORT_BYTES)]] = Field(default_factory=dict, max_length=3)
    telegram_uploads: list[Annotated[str, Field(max_length=MAX_TELEGRAM_EXPORT_BYTES)]] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def validate_sources(self):
        if sum((self.demo, bool(self.sources or self.telegram_uploads), self.preset is not None)) != 1:
            raise ValueError("Выберите готовый набор, свои источники или учебный пример")
        if len(self.sources) + len(self.telegram_uploads) > 3:
            raise ValueError("Выберите до трёх источников")
        if any(source.platform == "telegram_export" for source in self.sources):
            raise ValueError("Загрузите файл истории Telegram повторно.")
        self.sources = list({(source.platform, source.username): source for source in self.sources}.values())
        telegram_names = {source.username for source in self.sources if source.platform == "telegram"}
        self.telegram_exports = {
            StudentSource(platform="telegram", username=name).username: contents
            for name, contents in self.telegram_exports.items()
        }
        if any(len(contents.encode("utf-8")) > MAX_TELEGRAM_EXPORT_BYTES
               for contents in [*self.telegram_exports.values(), *self.telegram_uploads]):
            raise ValueError("Экспорт Telegram должен быть не больше 8 МБ.")
        if not self.telegram_exports.keys() <= telegram_names:
            raise ValueError("У файла экспорта должен быть выбранный Telegram-источник")
        for contents in self.telegram_uploads:
            try:
                source = telegram_export_source(telegram_export_payload(contents))
            except SourceUnavailable as exc:
                raise ValueError(str(exc)) from exc
            if source.username in self.telegram_exports:
                raise ValueError("Для каждого чата выберите один файл истории Telegram.")
            self.sources.append(source)
            self.telegram_exports[source.username] = contents
        return self
