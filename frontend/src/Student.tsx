import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, message, jobLevels, platforms, topics, types } from "./api";
import type { Collection, Daily, InterestSuggestions, JobLevel, Opportunity, OpportunityType, Profile, Source, Tag } from "./api";
import { OpportunityCard } from "./OpportunityCard";
import { Header } from "./Header";

const maxExportBytes = 8 * 1024 * 1024;
const rostovJobs = "https://hh.ru/search/vacancy/rss?area=76";
const donDevConf = "https://ddconf.ru/dondevconf-code";
const websiteSources = [rostovJobs, donDevConf, "https://rksi.ru/umirhack2026"];
const telegram = (username: string): Source => ({ platform: "telegram", username });
const website = (username: string): Source => ({ platform: "website", username });
const offeredTypes = (Object.keys(types) as OpportunityType[]).filter(type => type !== "learning");
const emptyProfileStatus = "Выбери курс и хотя бы один интерес, чтобы получить персональную подборку.";
type View = "loading" | "home" | "sources" | "profile" | "daily";
type SourceRow = { username: string; id: number; file?: File };

function Setup({ step, children }: { step: "sources" | "profile"; children: ReactNode }) {
  return <div className="setup-grid">
    <aside className="setup-aside">
      <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
      <h1>Твой следующий шаг в IT</h1>
      <p className="muted">Из выбранных источников сервис соберёт до трёх возможностей по твоему профилю.</p>
      <ol className="guide">
        <li aria-current={step === "sources" ? "step" : undefined}>Выбери источники</li>
        <li aria-current={step === "profile" ? "step" : undefined}>Укажи курс и интересы</li>
        <li>Открой подборку</li>
      </ol>
    </aside>
    <div>{children}</div>
  </div>;
}

function SourcesForm({ saved, preset, report, demo, aiAvailable, telegramAI, prepared, busy, onStart }: {
  saved: Source[]; preset: Daily["preset"]; report: Daily["report"]; demo: boolean; aiAvailable: boolean;
  telegramAI: boolean; prepared: boolean; busy: boolean; onStart: (value: Collection) => void;
}) {
  const active = preset ? [] : saved.filter(source => source.platform !== "vk");
  const failedTelegram = new Set(report.flatMap(({ status, source }) =>
    status === "error" && source?.platform === "telegram" ? [source.username] : []
  ));
  const [custom, setCustom] = useState(active.length > 0);
  const [rows, setRows] = useState<SourceRow[]>(() => (
    (active.length ? active : [{ username: "" }]).map(({ username }, id) => ({ username, id }))
  ));
  const [reading, setReading] = useState(false);
  const submitting = busy || reading;
  const [nextId, setNextId] = useState(rows.length);
  const [error, setError] = useState("");

  function change(id: number, patch: Partial<SourceRow>) {
    setRows(current => current.map(row => row.id === id ? { ...row, ...patch } : row));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!custom) {
      onStart({ preset: "default" });
      return;
    }
    const entries = rows.map(({ username, file }) => {
      const value = username.trim().replace(/\/$/, "");
      const source = websiteSources.includes(value) ? website(value) : telegram(value);
      return { source, file };
    });
    const sources = entries.map(({ source }) => source).filter(source => source.username);
    if (!sources.length) {
      setError("Добавь хотя бы один источник.");
      return;
    }
    if (sources.some(source => source.platform === "telegram" && /^https?:\/\//i.test(source.username)
      && !/^https:\/\/(?:t\.me|telegram\.me)\//i.test(source.username))) {
      setError("Вставь ссылку Telegram. Подключённые сайты уже есть в «Дефолтике».");
      return;
    }
    if (entries.some(({ file }) => file && file.size > maxExportBytes)) {
      setError("Размер одного экспорта Telegram должен быть не больше 8 МБ.");
      return;
    }
    if (entries.some(({ source, file }) => file && (!source.username || source.platform !== "telegram"))) {
      setError("Укажи Telegram-источник для файла экспорта.");
      return;
    }
    setReading(true);
    try {
      const exports: [string, string][] = [];
      for (const { source, file } of entries) {
        if (file) exports.push([source.username, await file.text()]);
      }
      onStart({ sources, telegram_exports: Object.fromEntries(exports) });
    } catch (problem) {
      setError(message(problem));
    } finally {
      setReading(false);
    }
  }

  return <Setup step="sources">
    <h2>Где искать?</h2>
    <p className="muted">Выбери готовый набор или добавь свои источники. Подборка учитывает интересы и уровень вакансий.</p>
    <form className="stack source-form" onSubmit={submit}>
      <fieldset className="source-options" disabled={submitting}>
        <legend>Источники подборки</legend>
        <label className="source-pack">
          <input type="radio" name="source-selection" checked={!custom}
            onChange={() => { setCustom(false); setError(""); }} />
          <span><strong>{prepared ? "Готовый каталог" : "Дефолтик"}</strong>
            <small>{prepared ? "Стажировки, вакансии и мероприятия уже собраны." : "Вакансии hh.ru, стажировки ASTON и Центр-инвест IT, анонсы DonDevConf, RndTech.Events и хакатонов ДГТУ."}</small></span>
        </label>
        <label className="source-pack">
          <input type="radio" name="source-selection" checked={custom}
            onChange={() => { setCustom(true); setError(""); }} />
          <span><strong>Свои источники</strong><small>Вставь ссылку или @username Telegram-канала. Для чата можно загрузить историю.</small></span>
        </label>
      </fieldset>
      {custom && <div className="stack source-custom">
        {rows.map(({ id, username, file }, index) => <div className="source-entry" key={id}>
          <div className="source-row">
            <label>Ссылка или @username {rows.length > 1 && index + 1}
              <input value={username} autoCapitalize="none" spellCheck={false} placeholder="https://t.me/канал или @username" disabled={submitting}
                onChange={event => change(id, { username: event.target.value })} maxLength={100} />
            </label>
            {rows.length > 1 && <button type="button" className="button remove-source" aria-label={`Удалить источник ${index + 1}`}
              disabled={submitting} onClick={() => setRows(current => current.filter(row => row.id !== id))}>×</button>}
          </div>
          {!websiteSources.includes(username.trim().replace(/\/$/, "")) && <details className="export-options" open={file || failedTelegram.has(username) ? true : undefined}>
            <summary>Загрузить историю Telegram-чата</summary>
            <p className="muted">Открой чат в Telegram Desktop → ⋮ → Экспорт истории чата. Выбери JSON и отключи медиа.</p>
            {telegramAI && <p className="muted">Текст сообщений из файла будет отправлен в NVIDIA для разбора.</p>}
            <label className="export-field">Файл Telegram Desktop (.json, до 8 МБ)
              <input type="file" accept=".json,application/json" disabled={submitting}
                onChange={event => change(id, { file: event.target.files?.[0] })} />
            </label>
          </details>}
        </div>)}
        {rows.length < 3 && <button type="button" className="button align-start" disabled={submitting} onClick={() => {
          setRows(current => [...current, { username: "", id: nextId }]);
          setNextId(nextId + 1);
        }}>+ Добавить источник</button>}
      </div>}
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="button primary wide" disabled={submitting}>{submitting ? "Загрузка…" : prepared && !custom ? "Открыть подборку" : "Собрать подборку"} <span aria-hidden="true">→</span></button>
    </form>
    {demo && <div className="inline-buttons under-form">
      <button type="button" className="text-button" disabled={submitting} onClick={() => onStart({ demo: true })}>
        Попробовать на учебных публикациях
      </button>
      {aiAvailable && <button type="button" className="button" disabled={submitting}
        onClick={() => onStart({ demo: true, use_ai: true })}>Проверить NVIDIA на учебных постах</button>}
    </div>}
  </Setup>;
}

function ProfileForm({ profile, tags, busy, collecting, aiAvailable, onSave }: {
  profile: Profile; tags: Tag[]; busy: boolean; collecting: boolean; aiAvailable: boolean;
  onSave: (value: Profile) => void;
}) {
  const [course, setCourse] = useState(profile.course);
  const [interests, setInterests] = useState(profile.interest_ids || []);
  const [preferredTypes, setPreferredTypes] = useState((profile.preferred_types || []).filter(type => type !== "learning"));
  const [preferredLevels, setPreferredLevels] = useState(profile.preferred_job_levels || []);
  const [error, setError] = useState("");
  const [interestText, setInterestText] = useState("");
  const [suggesting, setSuggesting] = useState(false);
  const [suggestionError, setSuggestionError] = useState("");
  const [suggestionStatus, setSuggestionStatus] = useState("");
  const visibleTags = tags.filter(tag => Object.hasOwn(topics, tag.code));

  async function suggest() {
    setSuggesting(true);
    setSuggestionError("");
    setSuggestionStatus("");
    try {
      const result = await api<InterestSuggestions>("/student/interest-suggestions", {
        method: "POST", body: { text: interestText.trim() },
      });
      const suggestedIds = visibleTags.filter(tag => result.topics.includes(tag.code)).map(tag => tag.id);
      setInterests(current => [...new Set([...current, ...suggestedIds])]);
      setPreferredTypes(current => [...new Set([...current, ...result.preferred_types])]);
      setPreferredLevels(current => [...new Set([...current, ...result.preferred_job_levels])]);
      setSuggestionStatus(suggestedIds.length || result.preferred_types.length || result.preferred_job_levels.length
        ? "Проверь выбранные варианты ниже и сохрани анкету."
        : "В тексте не нашлось подходящих вариантов. Их можно выбрать вручную.");
    } catch (problem) {
      setSuggestionError(message(problem));
    } finally {
      setSuggesting(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (suggesting) return;
    if (!course || !visibleTags.some(tag => interests.includes(tag.id))) {
      setError(emptyProfileStatus);
      return;
    }
    setError("");
    onSave({ course, interest_ids: interests, preferred_types: preferredTypes,
      preferred_job_levels: preferredLevels, profile_complete: true });
  }
  function toggle<T,>(all: T[], value: T): T[] {
    return all.includes(value) ? all.filter(element => element !== value) : [...all, value];
  }

  return <Setup step="profile">
    <h2>Что тебе подходит?</h2>
    <p className="muted">{collecting ? "Пока ты заполняешь профиль, сервис собирает публикации." : "Интересы и цель можно изменить в любой день."}</p>
    <form className="stack profile-form" onSubmit={submit}>
      <fieldset disabled={busy}>
        <legend>На каком ты курсе?</legend>
        <div className="chips">
          {[1, 2, 3, 4, 5, 6].map(year => <label className="choice" key={year}>
            <input type="radio" name="course" value={year} checked={course === year} onChange={() => setCourse(year)} />
            <span>{year} курс</span>
          </label>)}
        </div>
      </fieldset>
      {aiAvailable && <details className="source-custom">
        <summary>Подобрать интересы из текста</summary>
        <div className="stack">
          <label>Чем ты занимался и что ищешь?
            <textarea rows={3} maxLength={600} value={interestText} disabled={busy || suggesting}
              placeholder="Делал API на FastAPI, хочу стажировку"
              onChange={event => setInterestText(event.target.value)} />
          </label>
          <small>Текст будет отправлен в NVIDIA. Анкета сохранится после твоего подтверждения.</small>
          <button type="button" className="button align-start" disabled={busy || suggesting || interestText.trim().length < 3}
            onClick={() => void suggest()}>{suggesting ? "Подбираем…" : "Предложить варианты"}</button>
          {suggestionError && <p className="alert" role="alert">{suggestionError}</p>}
          {suggestionStatus && <p className="muted" role="status">{suggestionStatus}</p>}
        </div>
      </details>}
      <fieldset disabled={busy}>
        <legend>Что тебе интересно?</legend>
        <div className="chips">
          {visibleTags.map(tag => <label className="choice" key={tag.id}>
            <input type="checkbox" checked={interests.includes(tag.id)} onChange={() => setInterests(toggle(interests, tag.id))} />
            <span>{topics[tag.code]}</span>
          </label>)}
        </div>
      </fieldset>
      <fieldset disabled={busy}>
        <legend>Что хочешь найти? <small>Можно пропустить</small></legend>
        <div className="chips">
          {offeredTypes.map(type => <label className="choice" key={type}>
            <input type="checkbox" checked={preferredTypes.includes(type)} onChange={() => setPreferredTypes(toggle(preferredTypes, type))} />
            <span>{types[type]}</span>
          </label>)}
        </div>
      </fieldset>
      <fieldset disabled={busy}>
        <legend>Уровень вакансий <small>Без выбора — любой</small></legend>
        <div className="chips">
          {(Object.keys(jobLevels) as JobLevel[]).map(level => <label className="choice" key={level}>
            <input type="checkbox" checked={preferredLevels.includes(level)} onChange={() => setPreferredLevels(toggle(preferredLevels, level))} />
            <span>{jobLevels[level]}</span>
          </label>)}
        </div>
      </fieldset>
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="button primary wide" disabled={busy || suggesting}>{busy ? "Сохраняем…" : "Сохранить и открыть подборку"} <span aria-hidden="true">→</span></button>
    </form>
  </Setup>;
}

function dateLabel(day: string) {
  return new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" })
    .format(new Date(day + "T12:00:00Z"));
}

function Picks({ daily, profile, tags, busy, onEdit, onRetry, onEditSources }: {
  daily: Daily; profile: Profile; tags: Tag[]; busy: boolean;
  onEdit: () => void; onRetry: () => void; onEditSources: () => void;
}) {
  const failures = daily.classifier === "prepared" ? [] : daily.report.filter(item => item.status === "error");
  const selectedTopics = tags.filter(tag => profile.interest_ids.includes(tag.id) && Object.hasOwn(topics, tag.code));
  const subtitle = {
    new: "Запускаем сбор публикаций…",
    collecting: "Читаем публикации и проверяем совпадения с твоим профилем…",
    interrupted: "Сбор прервался. Попробуй запустить его снова.",
    error: "Не удалось прочитать выбранные источники.",
    profile_needed: emptyProfileStatus,
    ready: daily.items.length ? ""
      : "Сегодня совпадений нет. Можно изменить интересы или выбрать свои источники.",
  }[daily.status];

  return <>
    <section className="picks-intro">
      <div className="context"><span className="eyebrow">{daily.demo ? "Учебная подборка" : "Твоя подборка"}</span>
        <time dateTime={daily.day}>{dateLabel(daily.day)}</time></div>
      <div className="heading-row">
        <h1>Вот что тебе подходит</h1>
        {profile.profile_complete && <button type="button" className="button" onClick={onEdit}>← Изменить интересы</button>}
      </div>
      {subtitle && <p className="muted" role="status">{subtitle}</p>}
      {daily.classifier === "nvidia" && <p className="eyebrow">Учебные посты классифицированы NVIDIA</p>}
      {daily.classifier === "fallback" && <p className="alert" role="status">Для публикаций, которые NVIDIA не разобрала, сработали правила.</p>}
      <ul className="profile-summary" aria-label="Твои предпочтения">
        {profile.course && <li>{profile.course} курс</li>}
        {selectedTopics.map(tag => <li key={tag.id}>{topics[tag.code]}</li>)}
      </ul>
    </section>
    {failures.length > 0 && <ul className="source-warnings">
      {failures.map(({ source, reason }) => <li key={source.platform + source.username}>
        <strong>{platforms[source.platform]} · {source.username}</strong> — {reason}
      </li>)}
    </ul>}
    <div className="picks-grid">{daily.items.map(item => <OpportunityCard key={item.id} item={item} />)}</div>
    <div className="page-actions">
      {!daily.preset && failures.some(({ source }) => source.platform === "telegram") &&
        <button className="button" disabled={busy} onClick={onEditSources}>Загрузить историю Telegram</button>}
      {(daily.status === "interrupted" || daily.classifier === "fallback" || failures.length > 0) && <button className="button" disabled={busy} onClick={onRetry}>Повторить сбор</button>}
    </div>
  </>;
}

export function Student({ initialProfile, onLogout }: { initialProfile: Profile; onLogout: () => void }) {
  const [profile, setProfile] = useState(initialProfile);
  const [tags, setTags] = useState<Tag[]>([]);
  const [daily, setDaily] = useState<Daily>();
  const [catalog, setCatalog] = useState<Opportunity[]>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [selectedType, setSelectedType] = useState<OpportunityType | "all">("all");
  const [view, setView] = useState<View>("loading");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function showDay(data: Daily) {
    setDaily(data);
    if (data.status === "new") setView("sources");
    else if (data.status === "profile_needed" || (data.status === "collecting" && !data.profile_complete)) setView("profile");
    else setView("daily");
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function enter() {
      const [reference, state, result] = await Promise.all([
        api<Tag[]>("/tags", { signal }),
        api<Daily>("/student/daily", { signal }),
        api<{ profile_complete: boolean; items: Opportunity[] }>("/opportunities?view=all&limit=100", { signal }),
      ]);
      if (signal.aborted) return;
      setTags(reference);
      setDaily(state);
      setCatalog(result.items);
      setView("home");
      setCatalogLoading(false);
    }
    enter().catch(problem => {
      if (!signal.aborted) {
        setError(message(problem));
        setCatalogLoading(false);
      }
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (view !== "daily" || daily?.status !== "collecting" || busy) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const data = await api<Daily>("/student/daily", { signal: controller.signal });
        if (!controller.signal.aborted) showDay(data);
      } catch (problem) {
        if (!controller.signal.aborted) setError(message(problem));
      }
    }, 1400);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [daily, view, busy]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy(false);
    }
  }

  function start(body: Collection) {
    void run(async () => {
      await api("/student/daily", { method: "POST", body });
      const day = await api<Daily>("/student/daily");
      setDaily(day);
      if (!profile.profile_complete) setView("profile");
      else showDay(day);
    });
  }

  function save(next: Profile) {
    void run(async () => {
      const { course, interest_ids, preferred_types, preferred_job_levels } = next;
      const updated = await api<{ profile: Profile }>("/profile/student", {
        method: "PUT", body: { course, interest_ids, preferred_types, preferred_job_levels },
      });
      setProfile(updated.profile);
      setView("home");
    });
  }

  async function resumeDay(state: Daily, signal?: AbortSignal) {
    const saved: Collection | null = state.demo && state.demo_available ? { demo: true }
      : state.preset ? { preset: state.preset }
        : state.sources.length ? { sources: state.sources } : null;
    if (state.status === "new" && saved) {
      await api("/student/daily", { method: "POST", body: saved, signal });
      state = await api<Daily>("/student/daily", { signal });
    }
    if (!signal?.aborted) showDay(state);
  }

  function refresh() {
    void run(async () => resumeDay(await api<Daily>("/student/daily")));
  }

  const visibleCatalog = catalog.filter(item => {
    const query = search.trim().toLocaleLowerCase("ru");
    const searchValues = [
      item.title, item.summary, item.city || "",
      ...(item.topics || []).map(topic => topics[topic] || topic),
      ...(item.skills || []),
    ];
    const matchesSearch = !query || searchValues
      .some(value => value.toLocaleLowerCase("ru").includes(query));
    return matchesSearch && (selectedType === "all" || item.type === selectedType);
  });

  return <>
    <Header><nav aria-label="Разделы" className="topnav">
      <button className="text-button" aria-current={view === "home" ? "page" : undefined}
        onClick={() => { setError(""); setView("home"); }}>Главная</button>
      <button className="text-button" aria-current={view === "profile" ? "page" : undefined}
        onClick={() => { setError(""); setView("profile"); }}>Мой профиль</button>
      <button className="text-button" onClick={onLogout}>Выйти</button>
    </nav></Header>
    <main className="container">
      {error && <p className="alert top-alert" role="alert">{error}</p>}
      {view === "loading" && !error && <p className="page-space" role="status">Загружаем возможности…</p>}
      {view === "loading" && error && <div className="catalog-empty">
        <h3>Не удалось загрузить каталог</h3>
        <button className="button" type="button" onClick={() => window.location.reload()}>Повторить загрузку</button>
      </div>}
      {view === "home" && <>
        <section className="catalog-intro">
          <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
          <h1>Возможности для твоего развития</h1>
          <p className="muted">Стажировки, вакансии, хакатоны, мероприятия и образовательные программы.</p>
        </section>
        <section className="catalog-tools" aria-label="Поиск и фильтры">
          <label className="catalog-search">Поиск возможностей
            <input type="search" value={search} onChange={event => setSearch(event.target.value)}
              placeholder="Название, направление или город" />
          </label>
          <label>Тип возможности
            <select value={selectedType} onChange={event => setSelectedType(event.target.value as OpportunityType | "all")}>
              <option value="all">Все типы</option>
              {(Object.keys(types) as OpportunityType[]).map(type =>
                <option value={type} key={type}>{types[type]}</option>
              )}
            </select>
          </label>
        </section>
        <div className="catalog-meta">
          <h2>Актуальные возможности</h2>
          <span className="muted">{visibleCatalog.length} из {catalog.length}</span>
        </div>
        {catalogLoading && <p className="page-space" role="status">Загружаем каталог…</p>}
        {!catalogLoading && visibleCatalog.length === 0 && <div className="catalog-empty">
          <h3>Ничего не найдено</h3>
          <p className="muted">Попробуй изменить запрос или выбрать другой тип возможности.</p>
        </div>}
        <div className="picks-grid">
          {visibleCatalog.map(item => <OpportunityCard key={item.id} item={item} mode="catalog" />)}
        </div>
      </>}
      {view === "profile" && <ProfileForm profile={profile} tags={tags} busy={busy}
        aiAvailable={daily?.ai_available ?? false} collecting={false} onSave={save} />}
    </main>
  </>;
}