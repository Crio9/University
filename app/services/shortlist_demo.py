"""Synthetic source posts for a local, credential-free walkthrough."""

from datetime import timedelta

from app.schemas.raw_content import RawContentCreate


EXAMPLES = {
    "analytics": ("Разбор кейса по аналитике", "Приглашаем на митап по аналитике данных. Спикеры разберут кейс по прогнозированию спроса на реальном проекте."),
    "practice": ("Практика по аналитике", "Набираем на стажировку по аналитике только студентов первого курса."),
    "results": ("Итоги хакатона по AI", "Спасибо участникам! Подведены итоги хакатона по AI."),
    "data": ("Стажировка по анализу данных", "Набираем на стажировку по анализу данных. Предстоит строить отчёты и искать причины отклонений в метриках."),
    "hackathon": ("Хакатон по ML", "Приглашаем на хакатон по ML и аналитике данных. Любой курс."),
    "backend": ("Вакансия Junior Backend", "Вакансия Junior Backend. Ищем разработчика на FastAPI."),
    "frontend": ("Интенсив по Frontend", "Открыт набор на обучение Frontend и React."),
    "security": ("Хакатон по кибербезопасности", "Приглашаем на хакатон по кибербезопасности."),
    "devops": ("Стажировка DevOps", "Набираем на стажировку DevOps. Знакомство с Docker будет плюсом."),
    "research": ("Грант на исследование", "Принимаем заявки на грант для студенческих исследований."),
}


def demo_records(origin, now):
    records = []
    for offset, (slug, (title, description)) in enumerate(EXAMPLES.items()):
        source = f"{origin}/api/v1/student/demo/{slug}"
        action = source + "?action=true"
        records.append(RawContentCreate(
            source_type="shortlist_demo", external_id=slug, source_url=source,
            source_published_at=now - timedelta(seconds=offset),
            raw_text=f"{title}\n{description}\nПодать заявку: {action}",
            ingest_metadata={"title": title, "links": [action]},
        ))
    return records
