"""Shared eligibility checks for staff review and automatic publication."""
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.schemas.opportunity import ReviewedOpportunity
from app.services.university import audience_key


REGISTRATION = r"(?:регистрация|при[её]м заявок|подача заявок|набор)"
OPEN_REGISTRATION = re.compile(
    rf"\b(?:{REGISTRATION}\s+(?:уже\s+)?открыт[аы]?|открыт[аы]?\s+{REGISTRATION}"
    r"|(?:уже\s+)?можно\s+(?:подать заявку|зарегистрироваться)|принимаем заявки)\b"
)
UNAVAILABLE_REGISTRATION = re.compile(
    r"\b(?:закрыт\w*|заверш[её]н\w*|завершил\w*|приостановлен\w*|отмен[её]н\w*|подведены итоги"
    r"|билеты закончились|мест нет|регистрация недоступна"
    r"|откро[а-яё]+|открыва[а-яё]+|будет открыт\w*|стартует|начн[её]тся|ещ[её] не|пока не"
    r"|не открыт\w*|не начался|не принима[а-яё]+|открытие регистрации)\b"
    rf"|\b{REGISTRATION}(?:\s+открыт[аы]?)?\s*[:—–-]?\s+с\s+\d"
)
MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря"
)
DEADLINE = re.compile(
    rf"\b(?:{REGISTRATION}|регистраци[яию]|подать заявку|зарегистрироваться|заявки)"
    r"(?:(?:\s+(?:открыт[аы]?|принимаются|можно))?\s*[:—–-]?\s*до\s+|\s+завершается\s+)"
    r"(?:(?P<iso>\d{4}-\d{2}-\d{2})|(?P<numeric>\d{1,2}\.\d{1,2}\.\d{4})|"
    r"(?P<day>\d{1,2})\s+(?P<month>" + "|".join(MONTHS) + r")\s+(?P<year>\d{4}))\b"
    r"(?:\s*(?:г\.(?=\s|$)|года\b))?"
    r"(?:\s+(?:в\s+)?(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?:мск\b)?)?"
)
MOSCOW = ZoneInfo("Europe/Moscow")


def active(card, now):
    cutoffs = [value for value in (card.deadline, card.event_cutoff(), card.review_by) if value]
    return card.status == "published" and bool(cutoffs) and min(cutoffs) >= now


def publication_error(card, source_url):
    try:
        TypeAdapter(HttpUrl).validate_python(source_url)
    except ValidationError:
        return "Provide a valid source URL"
    local = audience_key(card.city or "") == "ростов-на-дону"
    if not (card.format == "online" or local and card.format in ("onsite", "hybrid")):
        return "Confirm online participation or Rostov venue"
    if not (card.type and card.title and card.summary and card.kind in ("open_call", "announcement")
            and (card.contact or card.action_url or card.instructions_in_source)
            and active(card, datetime.now(timezone.utc))):
        return "Confirm content, next action and validity dates"
    return None


def confirmed_deadline(text, deadline):
    if deadline is None:
        return False
    source_deadlines = set()
    for match in DEADLINE.finditer(text):
        # Defer unfamiliar time and timezone formats to the reviewer.
        tail = text[match.end():]
        if re.match(r"[\s,(\-+–]*?(?:\d|в\s+\d|utc\b|gmt\b|по\s+(?!моск))", tail):
            return False
        try:
            if match["iso"]:
                value = datetime.fromisoformat(match["iso"])
            elif match["numeric"]:
                value = datetime.strptime(match["numeric"], "%d.%m.%Y")
            else:
                value = datetime(int(match["year"]), MONTHS.index(match["month"]) + 1, int(match["day"]))
            if match["hour"] is not None:
                value = value.replace(hour=int(match["hour"]), minute=int(match["minute"]))
            else:
                value = value.replace(hour=23, minute=59, second=59)
        except ValueError:
            return False
        source_deadlines.add(value.replace(tzinfo=MOSCOW))
    return source_deadlines == {deadline}


def automatic_publication_reasons(raw, card):
    text = raw.raw_text.casefold()
    metadata = getattr(raw, "ingest_metadata", None) or {}
    reasons = []
    # Do not infer remote participation from online registration alone.
    remote = re.search(r"(?:онлайн[- ](?:хакатон|стажировк[аеуи]\b|курс|лекция|митап|семинар|формат)|(?:формат|участие|пройд[её]т|работа)\s*[:—–-]?\s*(?:полностью\s+)?(?:онлайн|удал[её]нно)|полностью онлайн)", text)
    local = audience_key(card.city or "") == "ростов-на-дону" and re.search(r"ростов[ае]?-на-дону", text)
    if not (remote if card.format == "online" else local and card.format in ("onsite", "hybrid")):
        reasons.append("location_unconfirmed")
    if card.kind not in ("open_call", "announcement"):
        reasons.append("not_an_open_opportunity")
    now = datetime.now(timezone.utc)
    if any(value and value < now for value in (card.deadline, card.event_cutoff())):
        reasons.append("expired")
    if UNAVAILABLE_REGISTRATION.search(text) or metadata.get("registration") in ("closed", "cancelled", "not_started"):
        reasons.append("registration_unavailable_or_ambiguous")
    elif not OPEN_REGISTRATION.search(text):
        reasons.append("open_registration_unconfirmed")
    if not confirmed_deadline(text, card.deadline):
        reasons.append("deadline_missing" if card.deadline is None else "deadline_unconfirmed")
    for value, field in ((card.event_start, "starts_at"), (card.event_end, "ends_at")):
        if value and value != source_datetime(metadata.get(field)):
            reasons.append("event_dates_need_review")
            break
    if metadata.get("catalog_source"):
        audience = (getattr(raw, "ai_result", None) or {}).get("target_audience") or {}
        names = card.faculties + card.programs
        if (audience.get("group") or not set(audience.get("course") or []).issubset(card.courses)
                or not set(audience.get("faculty") or []).issubset(card.faculties)
                or not set(audience.get("program") or []).issubset(card.programs)
                or any(audience_key(name) not in audience_key(text) for name in names)
                or card.courses and not re.search(r"курс[аеуыов]*", text)):
            reasons.append("audience_needs_review")
        links = set(metadata.get("links") or [])
        if getattr(raw, "source_type", None) != "telegram":
            links.add(raw.source_url)
        if not card.action_url or str(card.action_url) not in links:
            reasons.append("action_link_unconfirmed")
    candidate = card.model_copy(update={"status": "published", "instructions_in_source": True})
    if not reasons and publication_error(candidate, raw.source_url):
        reasons.append("publication_requirements_unmet")
    return reasons


def source_datetime(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def classify_publication(raw, proposal):
    card = ReviewedOpportunity.model_validate(proposal.model_dump())
    if automatic_publication_reasons(raw, card):
        return card
    return card.model_copy(update={"status": "published", "instructions_in_source": True})
