export const topics: Record<string, string> = {
  AI_DATA: "AI и данные",
  BACKEND: "Backend",
  FRONTEND: "Frontend",
  SECURITY: "Кибербезопасность",
  DEVOPS: "DevOps",
  RESEARCH: "Исследования",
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
export type Platform = "telegram" | "telegram_export" | "vk" | "website";
export type Reaction = "opened" | "clicked" | "dismissed" | "applied";
export type Feedback = "dismissed" | "applied";

export const platforms: Record<Platform, string> = {
  telegram: "Telegram",
  telegram_export: "История Telegram",
  vk: "VK",
  website: "Сайт",
};

export interface Source {
  platform: Platform;
  username: string;
  title?: string;
}

export interface Profile {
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

export interface InterestSuggestions {
  topics: string[];
  preferred_types: Exclude<OpportunityType, "learning">[];
  preferred_job_levels: JobLevel[];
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
  feedback?: Feedback | null;
}

export interface Daily {
  day: string;
  status: "new" | "collecting" | "interrupted" | "error" | "profile_needed" | "ready";
  demo_available: boolean;
  ai_available: boolean;
  telegram_ai_available: boolean;
  prepared_available: boolean;
  classifier: "nvidia" | "nvidia_live" | "nvidia_telegram" | "prepared" | "rules" | "fallback" | null;
  demo: boolean;
  sources: Source[];
  preset: "default" | null;
  profile_complete: boolean;
  report: (
    | { source: Source; status: "error"; reason: string }
    | { source: Source | null; status: "ok"; received: number }
  )[];
  items: Opportunity[];
}

export type Collection = { demo: true; retry?: boolean; use_ai?: boolean }
  | { preset: "default"; retry?: boolean }
  | { sources: Source[]; retry?: boolean; telegram_exports?: Record<string, string>; telegram_uploads?: string[] };

type RequestOptions = {
  method?: "GET" | "POST" | "PUT";
  body?: unknown;
  signal?: AbortSignal;
  keepalive?: boolean;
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
    keepalive: options.keepalive,
  });
  const result = await response.json().catch(() => null);
  if (response.ok) return result;
  if (response.status === 401 && !path.startsWith("/auth") && token === sessionStorage.getItem(tokenKey)) {
    window.dispatchEvent(new Event(sessionExpired));
  }
  if (response.status === 401) throw new Error("Проверь почту и пароль или войди заново.");
  if (response.status === 429) throw new Error("Слишком много запросов. Попробуй через минуту.");
  if (path === "/student/daily" && response.status === 422 && Array.isArray(result?.detail)) {
    const issues: { type?: string; msg?: string }[] = result.detail;
    const validation = issues.find(issue => issue?.type === "value_error" && typeof issue.msg === "string");
    if (validation?.msg) throw new Error(validation.msg.replace(/^Value error, /, ""));
  }
  throw new Error(typeof result?.detail === "string" ? result.detail : "Проверь введённые данные и попробуй снова.");
}

export function message(error: unknown): string {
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
