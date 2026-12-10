from datetime import datetime, timezone

import pytest

from app.models import RawContent
from app.services.student_opportunities import extracted_card, vacancy_levels
from app.services.student_sources import RKSI_URL, SourceUnavailable, StudentSource, vk_records


NOW = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)


def post(text, **metadata):
    return RawContent(
        source_type="telegram", external_id="it_61job:42",
        raw_text=text, source_url="https://t.me/it_61job/42",
        source_published_at=NOW, ingest_metadata=metadata,
    )


@pytest.mark.parametrize("text", [
    "Коллеги, как вы учили Backend?",
    "Мне кажется, эта вакансия Backend странная. Что думаете?",
    "Выкладываем итоги хакатона по AI. Спасибо участникам!",
    "Junior Backend — вакансия закрыта",
    "Приглашаем на Backend-семинар. Регистрация до 8 декабря.",
    "Приглашаем на Backend-семинар. Регистрация до 8 декабря 2026 года.",
])
def test_discussion_closed_and_expired_posts_do_not_become_cards(text):
    assert extracted_card(post(text), NOW) is None


def test_unknown_deadline_and_verified_contact_link():
    card = extracted_card(post("Вакансия Junior Backend\nОткликнуться: https://example.org/apply"), NOW)
    assert card.type == "junior_job"
    assert card.topics == ["BACKEND"]
    assert card.deadline is None
    assert str(card.action_url) == "https://example.org/apply"


def test_course_and_short_deadline_are_extracted():
    card = extracted_card(post("Набираем на стажировку по аналитике только студентов первого курса. "
                               "Регистрация до 11 декабря: https://example.org/form"), NOW)
    assert card.type == "internship"
    assert card.courses == [1]
    assert card.deadline.isoformat() == "2026-12-11T23:59:59+03:00"


def test_rksi_page_remains_expired_even_with_apply_link():
    assert StudentSource(platform="website", username=RKSI_URL).username == RKSI_URL
    assert extracted_card(post("Хакатон по AI. Регистрируйся прямо сейчас!",
                               ends_at="2026-04-05T23:59:59+03:00"), NOW) is None


def test_vk_has_stable_per_post_url_and_source_links():
    rows = vk_records({"response": {"items": [{
        "id": 8, "owner_id": -77, "date": 1796813000, "text": "Вакансия Backend",
        "attachments": [{"type": "link", "link": {"url": "https://example.org/apply"}}],
    }]}})
    assert rows[0].external_id == "-77_8"
    assert rows[0].source_url == "https://vk.com/wall-77_8"
    assert rows[0].ingest_metadata["links"] == ["https://example.org/apply"]
    assert StudentSource(platform="vk", username="https://vk.ru/HACKRND").username == "hackrnd"


@pytest.mark.parametrize("code,label", [(5, "отклонил токен"), (27, "запретил"), (29, "ограничил частоту")])
def test_vk_explains_common_api_failures_without_echoing_credentials(code, label):
    with pytest.raises(SourceUnavailable, match=label) as caught:
        vk_records({"error": {"error_code": code, "request_params": [{"key": "access_token", "value": "secret"}]}})
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("role,levels", [
    ("Senior DevOps Engineer", ("senior",)),
    ("Fullstack Developer (Backend, Middle / Senior)", ("middle", "senior")),
])
def test_vacancy_heading_after_hashtags_preserves_explicit_levels(role, levels):
    text = f"#вакансия #backend #devops\n\n{role}\nОткликнуться на сайте."
    card = extracted_card(post(text), NOW)
    assert card.title == role
    assert vacancy_levels(text) == levels


def test_junior_vacancy_can_mention_internships_and_senior_mentors():
    card = extracted_card(post("#вакансия #golang #junior #backend\n\nJunior Golang Developer\n"
                               "Опыт стажировки под руководством Senior-специалиста приветствуется."), NOW)
    assert card.type == "junior_job"
    assert card.topics == ["BACKEND"]


def test_generic_database_work_is_not_an_ai_interest():
    card = extracted_card(post("Вакансия Backend\nРабота с базами данных и FastAPI."), NOW)
    assert card.topics == ["BACKEND"]


def test_explicit_position_level_can_be_below_the_role_heading():
    assert vacancy_levels("#вакансия #devops\nDevOps-инженер\nУровень позиции: Senior") == ("senior",)


@pytest.mark.parametrize("heading", ["Инженер данных | Онлайн-обучение", "Подборка стажировок"])
def test_ai_cannot_publish_course_or_roundup_as_one_internship(heading):
    from app.schemas.opportunity import OpportunityFields

    raw = post(f"{heading}\nУчим анализировать данные на Python. После курса можно попасть на стажировку.")
    raw.opportunity_review = OpportunityFields(kind="open_call", type="internship", topics=["AI_DATA"]).model_dump()
    assert extracted_card(raw, NOW, model_classified=True) is None


def test_ai_hackathon_expires_on_last_day_in_title():
    from app.schemas.opportunity import OpportunityFields

    raw = post("❤️‍🔥\nГеймтон DatsEscape от DatsTeam 11–12 декабря!\nРегистрация здесь.")
    raw.source_published_at = datetime(2026, 12, 3, 10, tzinfo=timezone.utc)
    raw.opportunity_review = OpportunityFields(kind="open_call", type="hackathon", topics=["BACKEND"]).model_dump()
    card = extracted_card(raw, datetime(2026, 12, 10, tzinfo=timezone.utc), model_classified=True)
    assert card.event_end == datetime(2026, 12, 12, 20, 59, 59, tzinfo=timezone.utc)
    assert extracted_card(raw, datetime(2026, 12, 13, tzinfo=timezone.utc), model_classified=True) is None


@pytest.mark.parametrize(("kind", "text"), [
    ("event", "Ученые ДГТУ разрабатывают микроэлектронику\nКоманда изучает устойчивость компонентов."),
    ("event", "Вакансия дня: начальник отдела по производству фана\nПроходи мини-игры, чтобы получить сувениры."),
    ("grant", "Студенты ДГТУ создают VR-систему\nПроект получил грант по итогам конкурса."),
])
def test_ai_classification_does_not_make_news_or_promotions_open_calls(kind, text):
    from app.schemas.opportunity import OpportunityFields

    raw = post(text)
    raw.opportunity_review = OpportunityFields(kind="open_call", type=kind, topics=["AI_DATA"]).model_dump()
    assert extracted_card(raw, NOW, model_classified=True) is None
