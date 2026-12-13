"""Extract and rank actionable student opportunities from a bounded source batch."""

import re
from dataclasses import dataclass
from hashlib import sha256
from datetime import datetime, time, timedelta, timezone

from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.models import RawContent
from app.schemas.opportunity import JobLevel, OpportunityFields, OpportunityTopic, ReviewedOpportunity
from app.services.announcement_identity import announcement_key
from app.services.publication import DEADLINE, MONTHS, MOSCOW, OPEN_REGISTRATION, source_datetime
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"]+")


def text_links(text):
    return [match.rstrip(".,;:!?)]}") for match in URL_IN_TEXT.findall(text)]

CLOSED = re.compile(
    r"подведены итоги|итоги\s+(?:хакатона|конкурса)|состоялся\s+(?:хакатон|митап)|"
    r"(?:регистраци\w*|при[её]м заявок|набор)\s+(?:уже\s+|будет\s+)?"
    r"(?:закрыт\w*|закрыл\w*|заверш[её]н\w*|завершил\w*|отмен[её]н\w*|откроется|начн[её]тся)|"
    r"вакансия\s+закрыта|мест\s+нет|билеты\s+закончились|не\s+принимаем\s+заявки|"
    r"закрыли\s+(?:регистрацию|набор)|спасибо\s+участникам|ищу\s+работу",
    re.I,
)
INVITATION = re.compile(
    r"\b(?:приглашаем|набираем|наб[оё]р|ищем|регистраци[яию]|зарегистрируй\w*|зарегистрироваться|"
    r"отклик(?:нуться|айтесь)|принимаем|подать заявку|записаться|билеты|"
    r"заполняй(?:те)?\s+форму|открываем\s+стажировку|hiring|job opening)\b",
    re.I,
)
COURSE_OFFER = re.compile(
    r"\b(?:курсы|курс\s+(?:по|для)|онлайн[- ](?:курс|обучение)|"
    r"обучение от|(?:на|программа|набор\s+на)\s+(?:курсы?|обучение|интенсив)|семинар\w*)\b",
    re.I,
)
KINDS = {
    "internship": r"стажир[оё]в|\bстаж[её]р\w*\b|\bпрактик[ауе]\b|internship",
    "junior_job": r"ваканси|\bjob opening\b|\bhiring\b",
    "hackathon": r"хакатон|hackathon",
    "grant": r"\bгрант\w*\b|стипенди",
    "event": r"митап|meetup|конференци|\bвстреч[ауеи]\s+(?:со?\s+(?:спикер|эксперт|разработчик|команд)|по\s+)",
}
TOPICS = {
    "AI_DATA": r"\b(?:ai|ml|llm|python для данных)\b|\bdata (?:science|engineer|analyst)\w*\b|"
               r"(?:анализ|инженер|аналитик)\w*\s+данных|системн\w+\s+аналитик|машинн\w+ обучен|нейросет|искусственн\w+\s+интеллект",
    "BACKEND": r"backend|б[эе]кенд|django|fastapi|spring boot|\bjava\b|\bgolang\b|"
               r"\bpostgresql\b|(?:python[- ]разработ|разработ\w+\s+python)|\bfull[ -]?stack\b",
    "FRONTEND": r"frontend|фронтенд|\breact\b|\bvue\b|javascript|typescript|веб-разработ|\bfull[ -]?stack\b",
    "SECURITY": r"кибербезопас|информационн\w+ безопас|инфобез|\bctf\b|\bpentest\b|cyber\s+security",
    "DEVOPS": r"devops|kubernetes|\bdocker\b|\bsre\b|администрирован|linux\s+инфраструктур|инфраструктур\w+ решений",
    "RESEARCH": r"исследован|научн",
}
JOB_HEADING = re.compile(r"^\W*(?:#?вакансия\b|vacancy\b)", re.I)
TAG_PREFIX = re.compile(r"^(?:#\w+[\s,;]*)+")
RESUME_HEADER = re.compile(r"(?:^|\s)#(?:резюме|cv|ищуработу)\b|^\s*резюме\s*[:—–-]", re.I | re.M)
JOB_SEEKING = re.compile(
    r"\b(?:ищу (?:работу|стажировку|позицию|проект)|рассматриваю (?:предложения|вакансии)|looking for (?:a job|work))\b",
    re.I,
)
GENERIC_TITLE = re.compile(
    r"^(?:всем\s+привет|привет(?:ствуйте)?|добрый\s+(?:день|вечер)|здравствуйте|"
    r"вакансия|vacancy|ищем|hiring|анонс|стажировка|мероприятие)[.!:—–\s-]*$",
    re.I,
)
IT_WORK = re.compile(
    r"\b(?:back[ -]?end|front[ -]?end|full[ -]?stack|devops|sre|qa|software|data (?:engineer|scientist|analyst)|"
    r"fastapi|django|golang|java|python|javascript|typescript|react|vue|node\.js|postgresql|sql|"
    r"kubernetes|docker|rest api|grpc|websockets?|graphql|gitlab|ci/cd|ml|llm|ctf|pentest)\b|"
    r"б[эе]кенд|фронтенд|фулстек|программист|программирован|тестирован\w*\s+(?:по|приложен)|"
    r"машинн\w+ обучен|кибербезопас|информационн\w+ безопас|микросервис|серверн\w+\s+част|"
    r"разработ\w+\s+(?:(?:веб|мобильн\w+|серверн\w+)\s+)?(?:приложен|микросервис|программ|api)|"
    r"(?:аналитик|анализ|инженер)\w*\s+данных|\b(?:по|для)\s+аналитик[аеуи]\b|нейросет|системн\w+\s+аналитик",
    re.I,
)
EMPLOYMENT_TYPES = {"junior_job", "internship"}
LEVEL_MARKERS: dict[JobLevel, re.Pattern] = {
    "junior": re.compile(r"\b(?:junior|джуниор|джун|младш\w+)\b", re.I),
    "middle": re.compile(r"\b(?:middle|mid[- ]level|мидл)\b", re.I),
    "senior": re.compile(r"\b(?:senior|сеньор|старш\w+)\b", re.I),
    "lead": re.compile(r"\b(?:teamlead|techlead|team[- ]lead|tech[- ]lead|lead|тимлид|ведущ\w+)\b", re.I),
}
LEVEL_FIELD = re.compile(r"^\W*(?:уровень|грейд|level|seniority)(?:\s+(?:позиции|вакансии|кандидата))?\s*[:—–-]", re.I)


def vacancy_role(lines, heading):
    return next((role for line in lines[:6] if (role := TAG_PREFIX.sub("", line).strip())
                 and not GENERIC_TITLE.fullmatch(role)), heading)


def vacancy_levels(text: str) -> tuple[JobLevel, ...]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ("unknown",)
    role = vacancy_role(lines, lines[0])
    field = next((line for line in lines[:16] if LEVEL_FIELD.match(line)), "")
    levels = tuple(level for level, pattern in LEVEL_MARKERS.items() if pattern.search(f"{role} {field}"))
    if levels:
        return levels
    tags = TAG_PREFIX.match(lines[0])
    return tuple(level for level, pattern in LEVEL_MARKERS.items() if tags and pattern.search(tags[0])) or ("unknown",)
SHORT_DEADLINE = re.compile(
    r"(?:регистраци\w*|при[её]м заявок|подать заявку|откликнуться|заявки)"
    r"\s*(?:открыт[аы]?\s*)?[:—–-]?\s*до\s+(\d{1,2})\s+(" + "|".join(MONTHS)
    + r")\b(?!\s+\d{4})(?:\s+в\s+(\d{1,2}):(\d{2})\s*(?:мск\b)?)?",
)
COURSES = re.compile(r"(?:только|для|студент\w*)\s+(?:студент\w*\s+)?(первого|второго|третьего|четв[её]ртого|пятого|шестого|[1-6](?:\s*[-–,и]\s*[1-6])?)(?:-го)?\s+курс")
COURSE_WORDS = ("первого", "второго", "третьего", "четвертого", "пятого", "шестого")
APPLY = re.compile(r"регистраци|зарегистрир|отклик|подать заявку|подать анкету|apply|записаться", re.I)
LINK_OR_TAG = re.compile(r"https?://[^\s<>\"]+|(?<!\w)[@#]\w+", re.I)
BOILERPLATE = re.compile(
    r"^(?:ссылк[аи]|(?:онлайн[- ]?)?регистрация|зарегистрируй\w*|зарегистрироваться|"
    r"отклик\w*|подать\s+\w+|подробност\w*|подробнее|записать\w*|"
    r"контакт\w*|пиши(?:те)?|когда|где|дедлайн|срок\s+подачи|"
    r"дата\s+(?:проведения|регистрации)|заявки\s+до|при[её]м\s+заявок|"
    r"старт\s+(?:набора|группы|программы|стажировки)|заполняй\w*\s+форму|"
    r"выбирай\w*\s+направление|билеты|ит\s*[—–-]\s*тво[её]\s+призвание)\b",
    re.I,
)
SECTION_LABEL = re.compile(
    r"^(?:задачи|требования|условия|что\s+(?:будет|предстоит|предлагаем)|"
    r"для\s+кого|кому\s+подойд[её]т|что\s+нужно|чем\s+предстоит\s+заниматься)\s*[:—–-]?\s*$",
    re.I,
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])")
EVENT_MONTH_YEAR = r"\s+(?P<month>" + "|".join(MONTHS) + r")(?:\s+(?P<year>20\d{2}))?\b"
EVENT_DAY = re.compile(
    r"^\W*(?:когда\s*[:—–-]?\s*|дата\s+проведения\s*[:—–-]?\s*|дата\s*[:—–-]\s*)"
    r"(?P<day>\d{1,2})(?:\s*[-–—]\s*(?P<last_day>\d{1,2}))?"
    + EVENT_MONTH_YEAR, re.I | re.M,
)
EVENT_TITLE_RANGE = re.compile(
    r"\b\d{1,2}\s*[-–—]\s*(?P<day>\d{1,2})" + EVENT_MONTH_YEAR, re.I,
)
EVENT_LEADING_DAY = re.compile(
    r"^\s*(?:(?:понедельник|вторник|среда|четверг|пятница|суббота|воскресенье)\s*,\s*)?"
    r"(?P<day>\d{1,2})" + EVENT_MONTH_YEAR, re.I | re.M,
)
EVENT_INVITATION = re.compile(
    r"\b(?:приглашаем на|приходи(?:те)? на)\s+(?:митап|встречу|конференцию|хакатон)|"
    r"\bрегистраци\w*\s+(?:открыт\w*|обязательн\w*|здесь)|\bнужна регистрация\b", re.I,
)
GRANT_INVITATION = re.compile(
    r"\b(?:открыт\w*|начал\w*)\s+при[её]м заявок|\bпринимаем заявки|"
    r"\bподать заявку на (?:конкурс|грант)|\bобъявля\w* конкурс", re.I,
)
MULTI_OFFER = re.compile(r"^(?:дайджест|подборка|список)\b", re.I)
ROLE_DETAIL = re.compile(
    r"\b(?:впереди|предстоит|на стажировке|реальн\w+ проект\w*|в программе|спикер\w*)\b", re.I,
)
EDUCATION_REQUIRED = re.compile(r"\bнужн[оы]\s+оконченн\w+\s+[^.?!\n]*образование\b", re.I)
REMOTE_NATIONWIDE = re.compile(r"удал[её]нно\s+по\s+всей\s+(?:стране|россии)|из\s+любой\s+точки\s+россии", re.I)
RUSSIAN_TIMEZONES = re.compile(r"^\s*(?:рф|россия)\s*:?\s*utc\s*\+\s*(\d{1,2})\b", re.I | re.M)
URL = TypeAdapter(HttpUrl)


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def valid_url(value):
    try:
        return URL.validate_python(value)
    except ValidationError:
        return None


def source_deadline(text, published):
    deadlines = set()
    for match in DEADLINE.finditer(text):
        tail = text[match.end():]
        if re.match(r"[\s,(+-]*?(?:utc\b|gmt\b|по\s+(?!моск)|\d|в\s+\d)", tail):
            continue
        try:
            if match["iso"]:
                value = datetime.fromisoformat(match["iso"])
            elif match["numeric"]:
                value = datetime.strptime(match["numeric"], "%d.%m.%Y")
            else:
                value = datetime(int(match["year"]), MONTHS.index(match["month"]) + 1, int(match["day"]))
            cutoff = time(int(match["hour"]), int(match["minute"])) if match["hour"] else time(23, 59, 59)
            deadlines.add(datetime.combine(value.date(), cutoff, MOSCOW))
        except ValueError:
            continue
    for match in SHORT_DEADLINE.finditer(text):
        if not published:
            continue
        baseline = published.astimezone(MOSCOW)
        try:
            day = baseline.replace(month=MONTHS.index(match[2]) + 1, day=int(match[1]))
            if baseline.month == 12 and day.month == 1:
                day = day.replace(year=day.year + 1)
            cutoff = time(int(match[3]), int(match[4])) if match[3] else time(23, 59, 59)
            deadlines.add(datetime.combine(day.date(), cutoff, MOSCOW))
        except ValueError:
            continue
    # Multiple dates in an announcement may describe different stages.
    return min(deadlines) if deadlines else None


def course_rules(text):
    courses = set()
    for match in COURSES.finditer(text):
        values = match[1].replace("ё", "е")
        if values in COURSE_WORDS:
            courses.add(COURSE_WORDS.index(values) + 1)
            continue
        numbers = [int(value) for value in re.findall("[1-6]", values)]
        if len(numbers) == 2 and ("-" in values or "–" in values):
            courses.update(range(numbers[0], numbers[1] + 1))
        else:
            courses.update(numbers)
    return sorted(courses)


def short_text(text, limit):
    if len(text) <= limit:
        return text
    prefix = text[:limit - 1]
    return (prefix.rsplit(" ", 1)[0] if " " in prefix else prefix).rstrip(" ,;:") + "…"


def clean_snippet(line):
    text = LINK_OR_TAG.sub("", line)
    return re.sub(r"^[^\w«\"(]+", "", " ".join(text.split())).strip(" •|—–-")


def source_summary(lines, title, kind):
    excerpts = []
    for line in lines:
        fragment = clean_snippet(line)
        if fragment.casefold() == title.casefold() or SECTION_LABEL.fullmatch(fragment):
            continue
        for sentence in SENTENCE_END.split(fragment):
            if len(sentence) < 16 or BOILERPLATE.match(sentence) or EDUCATION_REQUIRED.search(sentence):
                continue
            excerpts.append(sentence)
    details = [part for part in excerpts if ROLE_DETAIL.search(part)] if kind in ("event", "internship") else []
    chosen = (details or excerpts)[:2]
    return short_text(" ".join(part if part.endswith((".", "!", "?")) else part + "." for part in chosen), 220)


def has_technical_work(text: str) -> bool:
    return bool(IT_WORK.search(LINK_OR_TAG.sub("", text)))


def student_title(text, lines, suggested):
    if suggested and " ".join(suggested.split()).casefold() in " ".join(text.split()).casefold():
        title = clean_snippet(suggested)
        if title and not GENERIC_TITLE.fullmatch(title) and not BOILERPLATE.match(title):
            return title
    return next(
        (title for line in lines if (title := clean_snippet(line))
         and not GENERIC_TITLE.fullmatch(title) and not BOILERPLATE.match(title)
         and not SECTION_LABEL.fullmatch(title)),
        "",
    )


def source_event_day(text, published):
    match = EVENT_DAY.search(text)
    if not match:
        # A range in the event title is an event date, unlike an isolated date elsewhere.
        heading = next((line for line in text.splitlines() if clean_snippet(line)), "")
        match = EVENT_TITLE_RANGE.search(heading) or EVENT_LEADING_DAY.search(text)
    if not match or not (published or match["year"]):
        return None
    month = MONTHS.index(match["month"].casefold()) + 1
    baseline = published.astimezone(MOSCOW) if published else None
    year = int(match["year"]) if match["year"] else baseline.year + int(baseline.month == 12 and month == 1)
    day = int(match.groupdict().get("last_day") or match["day"])
    try:
        return datetime(year, month, day, 23, 59, 59, tzinfo=MOSCOW)
    except ValueError:
        return None


def extracted_card(raw, now, *, model_classified=False):
    metadata = raw.ingest_metadata or {}
    if not valid_url(raw.source_url) and not (raw.source_type == "telegram" and metadata.get("telegram_export")):
        return None
    try:
        reviewed = ReviewedOpportunity.model_validate(raw.opportunity_review) if raw.opportunity_review else None
    except ValidationError:
        return None
    if reviewed and reviewed.status in ("archived", "rejected"):
        return None
    if raw.opportunity_edited and (not reviewed or reviewed.status != "published"):
        return None

    contents = raw.raw_text.casefold()
    lines = [line.strip() for line in raw.raw_text.splitlines() if line.strip()]
    heading = lines[0] if lines else ""
    published = utc(raw.source_published_at)
    if (not model_classified and CLOSED.search(contents)) or metadata.get("registration") in ("closed", "cancelled", "not_started"):
        return None

    # Reuse an existing classification when possible. A draft can enter the
    # private shortlist only with independent evidence from its source text.
    trusted = reviewed is not None and reviewed.status == "published"
    if reviewed and reviewed.kind in ("report", "cancelled"):
        return None
    if MULTI_OFFER.match(clean_snippet(heading)):
        return None
    if COURSE_OFFER.search(heading) and not re.search(KINDS["internship"], heading, re.I):
        return None
    kind = (reviewed.type if reviewed else None) or next(
        (kind for text in (heading.casefold(), contents) for kind, pattern in KINDS.items()
         if re.search(pattern, text)), None)
    if not trusted and not model_classified and JOB_HEADING.search(heading):
        role = vacancy_role(lines, heading)
        kind = "internship" if re.search(KINDS["internship"], role, re.I) else "junior_job"
    if not kind or kind == "learning":
        return None
    if not model_classified and (kind == "event" and not re.search(KINDS["event"], contents)
            or kind == "internship" and COURSE_OFFER.search(contents)
            and not re.search(KINDS["internship"], heading, re.I)
            and not re.search(r"\b(?:открываем|набираем\s+на|приглашаем\s+на)\s+стажиров", contents)):
        return None
    nationwide = bool(REMOTE_NATIONWIDE.search(contents))
    zones = RUSSIAN_TIMEZONES.findall(contents)
    if not model_classified and zones and "3" not in zones and not nationwide and "ростов-на-дону" not in contents:
        return None
    topic_text = metadata.get("topic_text", contents).casefold()
    topics = (reviewed.topics if reviewed else []) or [
        topic for topic, pattern in TOPICS.items() if re.search(pattern, topic_text)
    ]
    if not model_classified and topic_text == contents and "AI_DATA" not in topics and re.search(r"\b(?:по|для)\s+аналитик[аеуи]\b", contents):
        topics.append("AI_DATA")
    if not topics:
        return None
    if not trusted and not model_classified and not (metadata.get("registration") == "announced" or INVITATION.search(contents) or OPEN_REGISTRATION.search(contents)
                            or kind == "junior_job" and JOB_HEADING.search(heading)):
        return None

    deadline = reviewed.deadline if trusted and reviewed.deadline else source_deadline(contents, published)
    event_end = utc(source_datetime(metadata.get("ends_at"))) or (reviewed.event_cutoff() if reviewed else None)
    if not event_end and kind in ("event", "hackathon"):
        event_end = source_event_day(contents, published)
    if raw.source_type == "telegram" and not trusted:
        if kind in ("event", "hackathon") and not (event_end or deadline or EVENT_INVITATION.search(raw.raw_text)):
            return None
        if kind == "grant" and not GRANT_INVITATION.search(raw.raw_text):
            return None
    cutoffs = [value for value in (deadline, event_end, reviewed.review_by if trusted else None) if value]
    if any(value < now for value in cutoffs):
        return None
    if not cutoffs and (not published or published < now - timedelta(days=14)):
        return None

    links = list(dict.fromkeys(str(url) for value in [*metadata.get("links", []), *text_links(raw.raw_text)]
                               if (url := valid_url(value))))
    action = reviewed.action_url if reviewed and (trusted or str(reviewed.action_url) in links) else None
    if not action:
        action_candidates = [url for line in raw.raw_text.splitlines() if APPLY.search(line)
                             for value in text_links(line) if (url := valid_url(value))]
        if len(set(action_candidates)) == 1:
            action = action_candidates[0]
        elif len(links) == 1 and APPLY.search(raw.raw_text):
            action = valid_url(links[0])

    source_title = vacancy_role(lines, heading) if kind == "junior_job" else heading
    clean_title = clean_snippet(metadata.get("title") or source_title) or source_title
    base = reviewed or ReviewedOpportunity()
    if raw.source_type == "telegram" and not trusted:
        if kind in EMPLOYMENT_TYPES and not has_technical_work(raw.raw_text):
            return None
        clean_title = student_title(raw.raw_text, lines, base.title)
        if not clean_title:
            return None
        base = base.model_copy(update={"title": ""})
    title = short_text(re.sub(r"^что\s*:\s*", "", clean_title, flags=re.I), 110)
    summary = source_summary([line for line in lines[1:] if line != source_title], title, kind)
    requirement = EDUCATION_REQUIRED.search(raw.raw_text)
    return base.model_copy(update={
        "title": base.title or title, "summary": base.summary or summary,
        "kind": "open_call", "type": kind, "topics": topics, "deadline": deadline, "event_end": event_end,
        "city": base.city or metadata.get("city"),
        "format": metadata.get("format", "online" if nationwide else base.format),
        "conditions": base.conditions or metadata.get("conditions") or (requirement[0] + "." if requirement else ""),
        "action_url": action, "instructions_in_source": True,
        "courses": sorted(set(base.courses) | set(course_rules(contents))),
    })


def serialize(raw, card, reasons):
    return dict(card.model_dump(mode="json"), id=raw.id, source_url=raw.source_url,
                source_published_at=raw.source_published_at, match_reasons=reasons)


def match(card, profile, topics):
    if card.courses and profile.course not in card.courses:
        return None
    overlap = sorted(set(card.topics) & topics)
    preferred = card.type in (profile.preferred_types or [])
    reasons = [f"По интересу {topic}" for topic in overlap]
    if preferred:
        reasons.append("Вы выбрали этот тип возможности")
    if card.faculties or card.programs:
        reasons.append("Уточните условия участия")
    return 2 * len(overlap) + int(preferred), reasons


def student_post_id(source_type: str, external_id: str | None, url: str | None) -> int:
    # Fit the stable identifier in a JavaScript safe integer.
    digest = sha256(f"{source_type}\0{external_id or url or ''}".encode()).digest()
    return (int.from_bytes(digest[:7], "big") >> 3) or 1


@dataclass(frozen=True)
class StudentOpportunity:
    id: int
    card: ReviewedOpportunity
    source_url: str | None
    published_at: datetime | None
    expires_at: datetime
    event_key: str | None
    job_levels: tuple[JobLevel, ...]
    nvidia_topics: tuple[OpportunityTopic, ...] = ()
    ai_priority: int = 0


def source_candidate(record, now, proposal: OpportunityFields | None = None, *, model_classified=False):
    if record.source_type == "telegram" and (
        RESUME_HEADER.search(record.raw_text[:400]) or JOB_SEEKING.search(record.raw_text[:500])
    ):
        return None
    raw = RawContent(**record.model_dump())
    if proposal is not None:
        raw.opportunity_review = proposal.model_dump(mode="json", include=set(OpportunityFields.model_fields))
    card = extracted_card(raw, now, model_classified=model_classified)
    if card is None:
        return None
    published = utc(raw.source_published_at)
    source_end = utc(source_datetime((raw.ingest_metadata or {}).get("ends_at")))
    cutoffs = [value for value in (card.deadline, card.event_cutoff(), source_end) if value]
    expires_at = min(cutoffs) if cutoffs else published + timedelta(days=14)
    return StudentOpportunity(
        student_post_id(raw.source_type, raw.external_id, raw.source_url), card,
        raw.source_url, published, expires_at, announcement_key(raw),
        vacancy_levels(record.raw_text) if card.type == "junior_job" else (),
    )


def pick_students_cards(candidates, profile, topics, excluded, now):
    ranked = []
    levels = set(profile.preferred_job_levels or [])
    for candidate in candidates:
        card = candidate.card
        if candidate.id in excluded or candidate.expires_at < now or not topics.intersection(card.topics):
            continue
        if levels and candidate.job_levels and levels.isdisjoint(candidate.job_levels):
            continue
        matched = match(card, profile, topics)
        if matched is None:
            continue
        score, reasons = matched
        deadline = card.deadline.timestamp() if card.deadline else float("inf")
        published = candidate.published_at.timestamp() if candidate.published_at else 0
        rank = (-score, -candidate.ai_priority, deadline, -published, candidate.id)
        item = card.model_dump(mode="json") | {
            "id": candidate.id, "source_url": candidate.source_url,
            "source_published_at": candidate.published_at, "match_reasons": reasons,
            "job_levels": list(candidate.job_levels), "nvidia_topics": list(candidate.nvidia_topics),
        }
        ranked.append((rank, candidate.event_key or candidate.id, item))

    seen, picks = set(), []
    for _, key, item in sorted(ranked, key=lambda row: row[0]):
        if key in seen:
            continue
        seen.add(key)
        picks.append(item)
        if len(picks) == 3:
            break
    return picks
