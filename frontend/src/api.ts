export const topics: Record<string, string> = {
  "BACKEND": "Backend",
  "FRONTEND": "Frontend",
  "AI_DATA": "AI и данные",
  "SECURITY": "Кибербезопасность",
  "DEVOPS": "DevOps",
  "RESEARCH": "Научные исследования",
  "ML": "Машинное обучение",
  "NLP": "LLM и NLP",
  "CV": "Компьютерное зрение",
  "ANALYTICS": "Аналитика данных",
  "DATA_ENG": "Инженерия данных",
  "DB": "Базы данных",
  "WEB": "Веб-разработка",
  "MOBILE": "Мобильная разработка",
  "QA": "Тестирование ПО",
  "CLOUD": "Облачные технологии",
  "NETWORKS": "Компьютерные сети",
  "EMBEDDED": "Embedded и IoT",
  "ROBOTICS": "Робототехника",
  "GAMEDEV": "Разработка игр",
  "UX": "UX/UI-дизайн",
  "ALGORITHMS": "Алгоритмы",
  "PYTHON": "Python",
  "JAVA": "Java и Kotlin",
  "JS": "JavaScript и TypeScript",
  "CPP": "C и C++",
  "GO": "Go",
  "DOTNET": "C# и .NET",
  "USER_RESEARCH": "Исследования пользователей",
  "PRODUCT": "Управление продуктом",
  "STARTUPS": "Стартапы",
  "MARKETING": "Маркетинг и PR",
  "MEDIA": "Медиа и журналистика",
  "ART": "Искусство и дизайн",
  "FINANCE": "Экономика и финансы",
  "LAW": "Право",
  "HR": "HR и подбор персонала",
  "PSYCHOLOGY": "Психология",
  "EDUCATION": "Образование",
  "LANGUAGES": "Языки и перевод",
  "ENGINEERING": "Инженерия",
  "ARCHITECTURE": "Архитектура и города",
  "SCIENCE": "Естественные науки",
  "HEALTH": "Медицина",
  "ECOLOGY": "Экология",
  "VOLUNTEER": "Волонтёрство",
  "SPORT": "Спорт"
};

export const types = {
  internship: "Стажировка",
  junior_job: "Вакансия",
  hackathon: "Хакатон",
  grant: "Грант",
  event: "Мероприятие",
  learning: "Обучение",
};

export type OpportunityType = keyof typeof types;
export const jobLevels = {
  junior: "Junior",
  middle: "Middle",
  senior: "Senior",
  lead: "Lead",
  unknown: "Уровень не указан",
};
export type JobLevel = keyof typeof jobLevels;
export type Platform = "telegram";
export const platforms: Record<Platform, string> = {
  telegram: "Telegram",
};

export interface Source {
  platform: Platform;
  username: string;
  title?: string;
}

export interface Profile {
  goal: string;
  experience: string;
  course: number | null;
  interest_ids: number[];
  preferred_types: OpportunityType[];
  preferred_job_levels: JobLevel[];
  profile_complete: boolean;
}

export type Account =
  | { role: "student"; profile: Profile }
  | { role: "teacher" | "staff" | "admin"; profile: unknown };

export interface Tag {
  id: number;
  code: string;
}

export interface Opportunity {
  id: number;
  title: string;
  type: OpportunityType | null;
  summary: string;
  source_url: string | null;
  action_url: string | null;
  deadline: string | null;
  event_end: string | null;
  city: string | null;
  format: "online" | "onsite" | "hybrid" | "unknown";
  courses: number[];
  faculties: string[];
  programs: string[];
  conditions: string;
  contact: string | null;
  match_reasons: string[];
  job_levels?: JobLevel[];
  nvidia_topics?: string[];
}

export interface Daily {
  day: string;
  status: "new" | "collecting" | "interrupted" | "error" | "profile_needed" | "ready";
  empty_reason?: "sources" | "expired" | "course" | "topics" | "types" | "levels";
  ai_available: boolean;
  classifier: "nvidia" | null;
  sources: Source[];
  profile_complete: boolean;
  report: (
    | { source: Source | null; status: "error"; reason: string }
    | { source: Source | null; status: "ok"; received: number; cards?: number; cached?: number; missing?: number; outcomes?: Record<string, number> }
  )[];
  items: Opportunity[];
}

export type Collection = { sources: Source[]; retry?: boolean };

type RequestOptions = {
  method?: "GET" | "POST" | "PUT";
  body?: unknown;
  signal?: AbortSignal;
};

export const tokenKey = "token";
export const sessionExpired = "myuni:session-expired";

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const token = sessionStorage.getItem(tokenKey);
  const headers = new Headers();
  if (token) headers.set("Authorization", "Bearer " + token);
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  const response = await fetch("/api/v1" + path, {
    method: options.method,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    headers,
    signal: options.signal,
  });
  const result = await response.json().catch(() => null);
  if (response.ok) return result;
  if (response.status >= 500) throw new Error("Сервис временно недоступен. Попробуй ещё раз чуть позже.");
  if (response.status === 401 && !path.startsWith("/auth") && token === sessionStorage.getItem(tokenKey)) {
    window.dispatchEvent(new Event(sessionExpired));
  }
  if (response.status === 401) throw new Error("Проверь почту и пароль или войди заново.");
  if (response.status === 429) throw new Error(typeof result?.detail === "string" ? result.detail : "Слишком много запросов. Попробуй через минуту.");
  if (path === "/student/daily" && response.status === 422 && Array.isArray(result?.detail)) {
    const issues: { type?: string; msg?: string }[] = result.detail;
    const validation = issues.find(issue => issue?.type === "value_error" && typeof issue.msg === "string");
    if (validation) throw new Error("Проверь адрес источника. Нужна публичная ссылка t.me или @username.");
  }
  throw new Error(typeof result?.detail === "string" ? result.detail : "Проверь введённые данные и попробуй снова.");
}

export function message(error: unknown): string {
  if (error instanceof TypeError) return "Не удалось подключиться. Проверь интернет и попробуй снова.";
  return error instanceof Error ? error.message : "Не удалось выполнить запрос.";
}

export function safeUrl(value: string | null): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
}
