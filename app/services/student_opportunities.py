"""Extract and rank actionable student opportunities from a bounded source batch."""

import re
from dataclasses import dataclass
from hashlib import sha256
from datetime import datetime, time, timedelta, timezone

from pydantic import HttpUrl, TypeAdapter, ValidationError

from app.models import RawContent
from app.schemas.opportunity import JobLevel, OpportunityFields, ReviewedOpportunity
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
    r"\b(?:приглашаем|набираем|наб[оё]р|ищем|регистрация|зарегистрируй\w*|зарегистрироваться|"
    r"отклик(?:нуться|айтесь)|принимаем|подать заявку|записаться|hiring|job opening)\b",
    re.I,
)
KINDS = {
    "internship": r"стажир[оё]в|\bпрактик[ауе]\b|internship",
    "junior_job": r"ваканси|\bjunior\b|\bjob opening\b|\bhiring\b",
    "hackathon": r"хакатон|hackathon",
    "grant": r"\bгрант\w*\b|стипенди",
    "learning": r"обучени|интенсив|\b(?:онлайн[- ]курс|курсы)\b",
    "event": r"семинар|митап|вебинар|лекци|мастер[- ]класс|разбор\s+кейса|конференци",
}
TOPICS = {
    "AI_DATA": r"аналитик|\b(?:ai|ml|llm|python для данных)\b|\bdata (?:science|engineer|analyst)\w*\b|(?:анализ|инженер)\w*\s+данных|машинн\w+ обучен|нейросет",
    "BACKEND": r"backend|б[эе]кенд|django|fastapi|spring boot|\bjava\b|\bgolang\b",
    "FRONTEND": r"frontend|фронтенд|\breact\b|\bvue\b|javascript|typescript|веб-разработ",
    "SECURITY": r"кибербезопас|информационн\w+ безопас|\bctf\b|\bpentest\b",
    "DEVOPS": r"devops|kubernetes|\bdocker\b|администрирован",
    "RESEARCH": r"исследован|научн",
}
JOB_HEADING = re.compile(r"^\W*(?:#?вакансия\b|vacancy\b)", re.I)
TAG_PREFIX = re.compile(r"^(?:#\w+[\s,;]*)+")
LEVEL_MARKERS: dict[JobLevel, re.Pattern] = {
    "junior": re.compile(r"\b(?:junior|джуниор|джун|младш\w+)\b", re.I),
    "middle": re.compile(r"\b(?:middle|mid[- ]level|мидл)\b", re.I),
    "senior": re.compile(r"\b(?:senior|сеньор|старш\w+)\b", re.I),
    "lead": re.compile(r"\b(?:teamlead|techlead|team[- ]lead|tech[- ]lead|lead|тимлид|ведущ\w+)\b", re.I),
}
LEVEL_FIELD = re.compile(r"^\W*(?:уровень|грейд|level|seniority)(?:\s+(?:позиции|вакансии|кандидата))?\s*[:—–-]", re.I)


def vacancy_role(lines, heading):
    return next((role for line in lines[:6] if (role := TAG_PREFIX.sub("", line).strip())), heading)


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


def extracted_card(raw, now):
    if not valid_url(raw.source_url):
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
    metadata = raw.ingest_metadata or {}
    published = utc(raw.source_published_at)
    if CLOSED.search(contents) or metadata.get("registration") in ("closed", "cancelled", "not_started"):
        return None

    # Reuse an existing classification when possible. A draft can enter the
    # private shortlist only with independent evidence from its source text.
    trusted = reviewed is not None and reviewed.status == "published"
    if reviewed and reviewed.kind in ("report", "cancelled"):
        return None
    kind = (reviewed.type if reviewed else None) or next(
        (kind for kind, pattern in KINDS.items() if re.search(pattern, contents)), None
    )
    if not trusted and (kind == "junior_job" or JOB_HEADING.search(heading)):
        role = vacancy_role(lines, heading)
        if JOB_HEADING.search(heading) and not re.search(KINDS["internship"], role, re.I):
            kind = "junior_job"
    if not kind:
        return None
    topics = (reviewed.topics if reviewed else []) or [
        topic for topic, pattern in TOPICS.items() if re.search(pattern, contents)
    ]
    if not topics:
        return None
    if not trusted and not (INVITATION.search(contents) or OPEN_REGISTRATION.search(contents)
                            or kind == "junior_job" and JOB_HEADING.search(heading)):
        return None

    deadline = reviewed.deadline if trusted and reviewed.deadline else source_deadline(contents, published)
    event_end = utc(source_datetime(metadata.get("ends_at"))) or (reviewed.event_cutoff() if reviewed else None)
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
    title = (metadata.get("title") or source_title)[:110]
    description = []
    for line in lines[1:]:
        if kind == "junior_job" and line == source_title:
            continue
        for link in text_links(line):
            line = line.replace(link, "")
        line = line.strip()
        if line and not (APPLY.search(line) and line.endswith(":")):
            description.append(line)
    summary = " ".join(description)[:340].strip()
    if not summary and len(heading) > len(title):
        summary = heading[len(title):].strip()
    base = reviewed or ReviewedOpportunity()
    return base.model_copy(update={
        "title": base.title or title, "summary": base.summary or summary,
        "kind": "open_call", "type": kind, "topics": topics, "deadline": deadline,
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
    source_url: str
    published_at: datetime | None
    expires_at: datetime
    event_key: str | None
    job_levels: tuple[JobLevel, ...]


def source_candidate(record, now, proposal: OpportunityFields | None = None):
    raw = RawContent(**record.model_dump())
    if proposal is not None:
        raw.opportunity_review = proposal.model_dump(mode="json")
    card = extracted_card(raw, now)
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
        rank = (-score, deadline, -published, candidate.id)
        item = card.model_dump(mode="json") | {
            "id": candidate.id, "source_url": candidate.source_url,
            "source_published_at": candidate.published_at, "match_reasons": reasons,
            "job_levels": list(candidate.job_levels),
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
