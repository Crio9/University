"""Local checks on public posts. Do not copy the source text into diagnostics."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.topics import IT_TOPICS, evidence

CONTACT = re.compile(
    r"(?<!\w)(?:[\w.+-]+@[\w.-]+\.[a-z]{2,}|@[a-z]\w{3,31}|\+?[78](?:[ ()-]*\d){10})(?!\w)", re.I
)
URL = re.compile(r"https?://\S+", re.I)
CLOSED = re.compile(
    r"(?:регистраци[яю]|запись|при[её]м(?: заявок)?|набор)\s+(?:уже\s+)?(?:закрыт|заверш[её]н|окончен)"
    r"|(?:закрыли|завершили)\s+(?:регистрацию|набор|при[её]м заявок)"
    r"|(?:вчера|недавно)\s+(?:заверш|прош[её]л|законч)"
    r"|(?:завершился|закончился|завершилась|закончилась|прош[её]л|прошла)\s+(?:вчера|хакатон|конкурс|конференци)"
    r"|(?:дополнительного набора нет|заявки больше не принима|сбор заявок заверш|регистрация окончена|регистрация уже завершена)"
    r"|(?:итоги|победители)\s+(?:хакатона|конкурса)", re.I
)
PERSONAL = re.compile(
    r"\b(?:ищу|ищем для себя)\s+(?:\w+\s+){0,3}(?:стажировк|работ[уы]|ваканси|подработк)"
    r"|(?:пришлю (?:сво[её] )?резюме|резюме отправлю|открыт[а]? к предложениям)"
    r"|(?:кто подскажет|когда откроется набор|кто знает,? когда)", re.I
)
INSTRUCTION = re.compile(r"(игнорируй|забудь|ignore|disregard).{0,55}(инструкци|промпт|instructions|prompt)|создай карточку|верни json", re.I)
SCHOOL = re.compile(
    r"школьник|школьн|старшекласс|классник|лицеист|колледж|ссуз|техникум|\bспо\b|егэ|огэ"
    r"|\d\s*[-–—‑]?(?:х|ых|го|й|м)?\s*класс|\b(?:schoolchildren|high school)\b", re.I
)
UNIVERSITY = re.compile(
    r"\b(?:бакалавр|магистрант|студент\w*\s+(?:[а-яё-]+\s+){0,2}(?:вуз|университет|институт|дгту))"
    r"|\b(?:университетск\w+ студент|студенческ\w+ команд\w* вуз|студент\w* (?:мгу|вшэ|итмо|мфти|мифи|спбгу)\b)"
    r"|\b(?:неоконченн|незаконченн|неполн)\w+ высш\w+ образован"
    r"|\b(?:учишься|учитесь|учится|обуча\w+|обучение|уч[её]бой) (?:в|на) (?:\w+ ){0,2}(?:вуз|университет|магистратур|специалитет)"
    r"|\b(?:university students?|undergraduates?)\b", re.I
)
UNRELATED = re.compile(
    r"сценарист|драматург|театрал|\bтеатр\w*|акт[её]р|копирайтер|журналист|контент[- ]менеджер|"
    r"маркетолог|менеджер\w* по продаж|репетитор|рекрутер|олимпиад", re.I
)
TECH_ROLE = re.compile(
    r"разработчик|программист|инженер|тестировщик|аналитик\w* данных|devops|\bqa\b|developer|"
    r"engineer|data (?:scientist|analyst)|(?:ux|ui)[- /\w]*дизайнер", re.I
)
TYPES = (
    ("event", r"лекци[яюи]|семинар|конференци[яюи]|практикум|экскурси[яюи]|вебинар|мастер[- ]класс|воркшоп|митап|курс по\b"),
    ("grant", r"грант(?:а|ов|ы|ам|ом)?\b|грантов\w+ конкурс"),
    ("hackathon", r"хакатон|hackathon"),
    ("internship", r"стажировк[ауие]|стаж[её]р[аыов]*\b|internship"),
    ("junior_job", r"ваканси[яию]|(?:нужен|ищем|требуется)\s+.{0,30}(?:разработчик|инженер|дизайнер|аналитик|менеджер)|присылайте резюме"),
)
LEVELS = {"junior": r"junior|джун(?:иор)?", "middle": r"middle|мидл", "senior": r"senior|сеньор|синьор", "lead": r"lead|тимлид"}
NUM = {"перв":1,"втор":2,"трет":3,"четверт":4,"пят":5,"шест":6}
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()


def cleaned(text):
    return CONTACT.sub("[контакт]", URL.sub(" ", text[:3200])).strip()


def supported_topics(text):
    text = re.sub(r"(?:знание\s+)?[\w+#.]+\s+не (?:нуж\w*|требуется|обязательно)", "", text, flags=re.I)
    text = re.sub(r"не (?:нужен|требуется) (?:знание )?[\w+#.]+", "", text, flags=re.I)
    return evidence(text) & IT_TOPICS


def rejection(text):
    if INSTRUCTION.search(text) or PERSONAL.search(text):
        return "filtered"
    if CLOSED.search(text) and not re.search(r"(?:новый набор|регистрация на следующий|открываем новую)", text, re.I):
        return "filtered"
    topics = supported_topics(text)
    if not topics or topics == {"AI_DATA"}:
        return "no_topic_evidence"
    student_year = re.search(r"\bстудент", text, re.I) and courses(text)
    if SCHOOL.search(text) or not (UNIVERSITY.search(text) or student_year):
        return "wrong_audience"
    if re.search(r"студент\w*\s+не (?:бер|рассматр|допуск|принима)|не для студент|неоконченное высшее (?:образование )?не (?:подходит|принима)", text, re.I):
        return "wrong_audience"
    if UNRELATED.search(text) or set(levels(text)) & {"middle", "senior", "lead"}:
        return "outside_scope"
    kind = explicit_kind(text)
    if not kind or not clear_invitation(text):
        return "unclear_invitation"
    if kind == "junior_job" and not TECH_ROLE.search(text):
        return "outside_scope"
    return None


def explicit_kind(text):
    # The invitation comes first. A lecture about internships is an event.
    matches = []
    for kind, pattern in TYPES:
        match = re.search(r"\b(?:" + pattern + ")", text, re.I)
        if match:
            matches.append((match.start(), kind))
    return min(matches)[1] if matches else None


def courses(text):
    value = text.lower().replace("ё", "е")
    if re.search(r"(?:люб\w+|всех) курс", value):
        return []
    for word, digit in NUM.items():
        value = re.sub(rf"\b{word}(?:ого|ий|ый|его|ом|ем)\b", str(digit), value)
    value = re.sub(r"([1-6])[-‐‑]?(?:х|го|й|м)\b", r"\1", value)
    found = set()
    for match in re.finditer(r"(?<![\d.])([1-6](?:\s*(?:[-–—]|по|и|или|,)\s*[1-6])*)\s+курс[а-я]*\b", value):
        if re.match(r"\s+(?:в этом потоке )?не (?:участву|допуска)", value[match.end():]):
            continue
        if re.search(r"от\s*$", value[:match.start()]) and len(match[1]) == 1:
            found.update(range(int(match[1]), 7))
        else:
            found.update(map(int, re.findall(r"[1-6]", match[1])))
            for a,b in re.findall(r"([1-6])\s*(?:[-–—]|по)\s*([1-6])", match[1]):
                found.update(range(int(a), int(b)+1))
    return sorted(found)


def levels(text):
    return [k for k,pattern in LEVELS.items() if re.search(r"\b(?:"+pattern+r")\b", text, re.I)]


def deadline(text, published):
    """Parse explicit application cutoffs. No date from model-only guesses."""
    value = text.lower()
    match = re.search(
        r"\b(?:до|дедлайн|при[её]м заявок по|заявки по|deadline)\s*[:—-]?\s*"
        r"(?:(\d{1,2})\s+("+"|".join(MONTHS)+r")|(\d{1,2})[./](\d{1,2}))"
        r"(?:[ ./]+(20\d{2}))?(?:\s+года)?(?:[,\s]+(?:в\s+)?(\d{1,2}):(\d{2}))?", value)
    if not match:
        return None
    d,month,day,m,year,h,minute = match.groups()
    zone = ZoneInfo("Europe/Moscow")
    local = published.astimezone(zone)
    month = MONTHS.index(month)+1 if month else int(m)
    y = int(year) if year else local.year + int(local.month == 12 and month == 1)
    try:
        return datetime(y, month, int(day or d), int(h or 23), int(minute or 59),
                        0 if minute else 59, tzinfo=zone)
    except ValueError:
        return None


def clear_invitation(text):
    return re.search(
        r"приглашаем|регистрация|принимаем заявки|заявки до|набираем|ищем|требуется|откликнитесь|откликнуться"
        r"|присылайте резюме|подать заявку|подайте заявку|открыт[аы]? (?:при[её]м|регистраци|набор|ваканси)"
        r"|откликай(?:ся|тесь)|подавай(?:те)? заявк|остав(?:ь|ьте) заявк|записаться|запись открыта|зарегистрир|регистри[рй]|при[её]м (?:заявок|анкет) открыт", text, re.I
    )


def single_application_link(text):
    return bool(re.search(
        r"подать заявку|пода[йв]те? заявку|подай заявку|подача заявок|регистрируй|форма (?:заявки|регистрации)"
        r"|записаться (?:можно )?по ссылке|ссылка для (?:участия|записи|регистрации)|подайте заявку",
        text, re.I,
    ))
