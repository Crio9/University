"""Public vocabulary and evidence in the original message, never in the AI summary."""
import re

VOCABULARY = {
    "BACKEND": ("Backend", r"backend|back-end|бэкенд|бекенд|бэкен[дт]|серверн\w* разработ|fastapi|django|spring boot|node\.js"),
    "FRONTEND": ("Frontend", r"frontend|front-end|фронтенд|react|vue|angular|веб-разработ|javascript|typescript"),
    "AI_DATA": ("AI и данные", r"\b(ai|ии|ml|llm|nlp|pytorch|tensorflow|gpt|data science|data analyst)\b|искусственн\w+ интеллект|нейросет|машинн\w+ обуч|анал(?:из|итик)\w* данных|компьютерн\w+ зрени|дата-сайен"),
    "SECURITY": ("Кибербезопасность", r"кибербез|информационн\w+ безопас|безопасност\w* (по|приложений|сетей)|\b(ctf|иб|appsec|infosec|soc|cybersecurity|pentest)\b|пентест|уязвимост"),
    "DEVOPS": ("DevOps", r"devops|девопс|kubernetes|docker|ci/cd|\bsre\b|terraform|k8s"),
    "RESEARCH": ("Научные исследования", r"научн\w+ исследован|лабораторн\w+ исследован|исследовани\w* (в области )?(ии\b|алгоритм|нейросет|программн|вычислит)|computer science|информатик"),
    "ML": ("Машинное обучение", r"\b(ml|pytorch|tensorflow|catboost|mlops)\b|machine learning|рекомендательн\w+ систем|(?:обучать|обучение|обучить)(?: и внедрять)? модел|машинн\w+ обуч|нейросет"),
    "NLP": ("LLM и NLP", r"\b(llm|nlp|gpt|rag|chatgpt)\b|языков\w+ модел|обработк\w+ естественн"),
    "CV": ("Компьютерное зрение", r"компьютерн\w+ зрени|computer vision|opencv|распознаван\w+ изображен"),
    "ANALYTICS": ("Аналитика данных", r"анал(?:из|итик)\w* данных|data analy|power bi|tableau|clickhouse"),
    "DATA_ENG": ("Инженерия данных", r"data engineer|инженер\w* данных|airflow|kafka|hadoop|apache spark"),
    "DB": ("Базы данных", r"\bsql\b|postgres|mysql|mongodb|баз\w+ данных|redis|clickhouse"),
    "WEB": ("Веб-разработка", r"веб-разработ|web dev|fullstack|full-stack|html|css|javascript|typescript|react|django"),
    "MOBILE": ("Мобильная разработка", r"android|ios\b|flutter|swiftui|мобильн\w+ (приложени|разработ)"),
    "QA": ("Тестирование ПО", r"\bqa\b|тестировщик|автотест|тестировани\w* (по\b|приложен|программ)|selenium|playwright"),
    "CLOUD": ("Облачные технологии", r"облачн\w+ (технолог|платформ|инфраструктур)|\b(aws|azure|gcp|cloud)\b"),
    "NETWORKS": ("Компьютерные сети", r"сетев\w+ (инженер|протокол|администр)|компьютерн\w+ сет|tcp/ip|cisco"),
    "EMBEDDED": ("Embedded и IoT", r"embedded|микроконтроллер|arduino|встраиваем\w+ систем|\biot\b|интернет вещей"),
    "ROBOTICS": ("Робототехника", r"робототех|роботик|robotics|ros2"),
    "GAMEDEV": ("Разработка игр", r"геймдев|gamedev|разработ\w+ игр\b|unity|unreal engine|godot"),
    "UX": ("UX/UI-дизайн", r"\b(ux|ui|figma)\b|дизайн\w* интерфейс"),
    "ALGORITHMS": ("Алгоритмы", r"алгоритм\w* и структур|спортивн\w+ программирован|олимпиад\w* по программирован|leetcode|codeforces"),
    "PYTHON": ("Python", r"\bpython\b|питон\b|django|fastapi"),
    "JAVA": ("Java и Kotlin", r"\b(java|kotlin|jvm)\b|spring boot"),
    "JS": ("JavaScript и TypeScript", r"javascript|typescript|node\.js|\b(react|vue|angular|js)\b"),
    "CPP": ("C и C++", r"c\+\+|си плюс плюс|язык\w* си\b|\bc/c\b"),
    "GO": ("Go", r"golang|\bgo[- ](разработ|developer)|(?:на|по|язык|языке) go\b"),
    "DOTNET": ("C# и .NET", r"c#|\.net\b|dotnet"),
    "USER_RESEARCH": ("Исследования пользователей", r"интервью|custdev|кастдев|исследовани\w* пользовател|поговор\w* с пользовател|броса\w+ регистрац|отказ\w* от регистрац|юзабилити"),
    "PRODUCT": ("Управление продуктом", r"продакт|продуктов\w+ (менедж|аналит|команд)|product manager|гипотез\w* продукт"),
    "STARTUPS": ("Стартапы", r"стартап|акселератор|предпринимател|бизнес-проект"),
    "MARKETING": ("Маркетинг и PR", r"маркетинг|продвижени|рекламн\w+ кампан|\bpr\b|пиар"),
    "MEDIA": ("Медиа и журналистика", r"журналист|редакци|репортаж|копирайт|медиа|smm|контент"),
    "ART": ("Искусство и дизайн", r"дизайн|иллюстрац|анимаци|художник|кино|фотограф|живопис|искусств[оау]\b"),
    "FINANCE": ("Экономика и финансы", r"финанс(?!ирован)|экономи|страхован|налог|бухгалтер|инвестиц"),
    "LAW": ("Право", r"юрис|юридич|налог|правов|права\b|право\b"),
    "HR": ("HR и подбор персонала", r"рекрут|подбор персонала|\bhr\b|управлени\w+ персонал"),
    "PSYCHOLOGY": ("Психология", r"психолог|психотерап"),
    "EDUCATION": ("Образование", r"педагог|преподаван|репетитор|методист|наставничеств"),
    "LANGUAGES": ("Языки и перевод", r"переводчик|лингвист|иностранн\w+ язык|английск\w+ язык"),
    "ENGINEERING": ("Инженерия", r"инженер-конструктор|машиностро|проектировани|электротех|сопромат|\bcad\b"),
    "ARCHITECTURE": ("Архитектура и города", r"архитектур\w* (здан|город)|урбанист|градостро|благоустройств"),
    "SCIENCE": ("Естественные науки", r"физик|биолог|хими[яию]|математик|астроном"),
    "HEALTH": ("Медицина", r"медицин|врач|клиническ|фармацевт"),
    "ECOLOGY": ("Экология", r"эколог|устойчив\w+ развити|переработк\w+ отход"),
    "VOLUNTEER": ("Волонтёрство", r"волонт[её]р|добровольче|благотворит"),
    "SPORT": ("Спорт", r"спортивн\w+ (турнир|мероприяти|соревнован)|футбол|баскетбол|марафон по бегу"),
}
# Keep the full dictionary for existing profiles and clients.
IT_TOPICS = frozenset("""
    BACKEND FRONTEND AI_DATA SECURITY DEVOPS ML NLP CV ANALYTICS DATA_ENG DB WEB
    MOBILE QA CLOUD NETWORKS EMBEDDED ROBOTICS GAMEDEV UX ALGORITHMS PYTHON JAVA JS CPP GO DOTNET
""".split())
TAGS = {code: name for code, (name, _) in VOCABULARY.items()}
PATTERNS = {code: re.compile(pattern, re.I) for code, (_, pattern) in VOCABULARY.items()}


def evidence(text):
    found = {code for code, pattern in PATTERNS.items() if pattern.search(text)}
    if found & {"ML", "NLP", "CV", "ANALYTICS", "DATA_ENG"}:
        found.add("AI_DATA")
    return found


def practical_tasks(text):
    """Distinguish doing a task from attending a talk about it."""
    tasks = set()
    for pattern, task in (
        (r"(прове[дс]\w*|взя\w*|брать|провод\w*).{0,35}интервью|поговор\w* с пользовател", "interview"),
        (r"(вылож\w*|опубликов\w*|опублику\w*|разверн\w*|запуст\w*|задепло\w*).{0,35}(сайт|страниц|приложени)", "deploy"),
        (r"(сверста\w*|созда\w*|разработа\w*).{0,25}(сайт|страниц|лендинг)", "web"),
        (r"(обуч\w*|постро\w*).{0,25}(модел|нейросет)", "train"),
    ):
        if re.search(pattern, text, re.I):
            tasks.add(task)
    return tasks


def fits_experience(answer, conditions):
    if not answer or not conditions:
        return False
    if re.search(r"пока ничего|нет опыта|без опыта", answer, re.I):
        return bool(re.search(r"без опыта|с нуля|для начинающих|опыт не требуется", conditions, re.I))
    skills = evidence(answer)
    if re.search(r"верстал|сверста|вёрстк|верстк", answer, re.I):
        skills.add("WEB")
    return bool(skills & evidence(conditions))
