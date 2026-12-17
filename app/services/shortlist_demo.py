"""One fixed defense walkthrough. Demo cards never call NVIDIA."""

from datetime import timedelta

from app.schemas.opportunity import ReviewedOpportunity
from app.services.student_opportunities import StudentOpportunity, student_post_id

EXAMPLES = {
    "analytics": ("Разбор кейса по аналитике", "event", "AI_DATA", "Спикеры разберут кейс по прогнозированию спроса."),
    "data": ("Стажировка по анализу данных", "internship", "AI_DATA", "Предстоит строить отчёты и искать причины отклонений."),
    "hackathon": ("Хакатон по ML", "hackathon", "AI_DATA", "Соберите модель для анализа открытых данных."),
    "backend": ("Вакансия Junior Backend", "junior_job", "BACKEND", "В учебном примере команда ищет разработчика на FastAPI."),
    "frontend": ("Стажировка Frontend", "internship", "FRONTEND", "Соберите интерфейс на React."),
    "security": ("Хакатон по кибербезопасности", "hackathon", "SECURITY", "Разберите задачи на безопасность ПО."),
    "devops": ("Стажировка DevOps", "internship", "DEVOPS", "Знакомство с Docker будет плюсом."),
    "research": ("Грант на исследование", "grant", "RESEARCH", "Подготовьте описание студенческого исследования."),
}


def demo_candidates(origin, now):
    candidates = []
    for slug, (title, kind, topic, summary) in EXAMPLES.items():
        source = f"{origin}/api/v1/student/demo/{slug}"
        card = ReviewedOpportunity(
            title=title, type=kind, topics=[topic], summary=summary, action_url=source + "?action=true",
        )
        candidates.append(StudentOpportunity(
            student_post_id("shortlist_demo", slug, source), card, source,
            now, now + timedelta(days=1),
        ))
    return candidates
