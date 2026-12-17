import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, message, jobLevels, platforms, topics, types } from "./api";
import type { Collection, Daily, JobLevel, OpportunityType, Profile, Source, Tag } from "./api";
import { OpportunityCard } from "./OpportunityCard";
import { Header } from "./Header";

const maxExportBytes = 8 * 1024 * 1024;
const telegram = (username: string): Source => ({ platform: "telegram", username });
const offeredTypes = (Object.keys(types) as OpportunityType[]).filter(type => type !== "learning");
const emptyProfileStatus = "Выбери курс и хотя бы один интерес, чтобы получить персональную подборку.";
type View = "loading" | "sources" | "profile" | "daily";
type SourceRow = { username: string; id: number; file?: File; title?: string };

function Setup({ step, children }: { step: "sources" | "profile"; children: ReactNode }) {
  return <div className="setup-grid">
    <aside className="setup-aside">
      <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
      <h1>Твой следующий шаг в IT</h1>
      <p className="muted">Из выбранных источников сервис соберёт до трёх возможностей по твоему профилю.</p>
      <ol className="guide">
        <li aria-current={step === "profile" ? "step" : undefined}>Укажи курс и интересы</li>
        <li aria-current={step === "sources" ? "step" : undefined}>Выбери источники</li>
        <li>Открой подборку</li>
      </ol>
    </aside>
    <div>{children}</div>
  </div>;
}

function SourcesForm({ saved, preset, report, demo, aiAvailable, prepared, busy, onStart }: {
  saved: Source[]; preset: Daily["preset"]; report: Daily["report"]; demo: boolean; aiAvailable: boolean;
  prepared: boolean; busy: boolean; onStart: (value: Collection) => void;
}) {
  const active = preset ? [] : saved;
  const failedTelegram = new Set(report.flatMap(({ status, source }) =>
    status === "error" && source?.platform === "telegram" ? [source.username] : []
  ));
  const [custom, setCustom] = useState(active.length > 0 || !prepared);
  const [rows, setRows] = useState<SourceRow[]>(() => (
    active.length ? active.map((source, id) => source.platform === "telegram_export"
      ? { id, username: "", title: source.title } : { id, username: source.username })
      : [{ id: 0, username: "" }]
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
      const source = telegram(value);
      return { source, file };
    });
    const sources = entries.map(({ source }) => source).filter(source => source.username);
    if (!sources.length && !entries.some(({ file }) => file)) {
      setError("Добавь хотя бы один источник.");
      return;
    }
    if (sources.some(source => source.platform === "telegram" && /^https?:\/\//i.test(source.username)
      && !/^https:\/\/(?:t\.me|telegram\.me)\//i.test(source.username))) {
      setError("Вставь ссылку на публичный Telegram-канал.");
      return;
    }
    if (entries.some(({ file }) => file && file.size > maxExportBytes)) {
      setError("Размер одного экспорта Telegram должен быть не больше 8 МБ.");
      return;
    }
    setReading(true);
    try {
      const exports: [string, string][] = [];
      const uploads: string[] = [];
      for (const { source, file } of entries) {
        if (!file) continue;
        const contents = await file.text();
        if (source.username) exports.push([source.username, contents]);
        else uploads.push(contents);
      }
      onStart({ sources, telegram_exports: Object.fromEntries(exports), telegram_uploads: uploads });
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
      {prepared && <fieldset className="source-options" disabled={submitting}>
        <legend>Источники подборки</legend>
        <label className="source-pack">
          <input type="radio" name="source-selection" checked={!custom}
            onChange={() => { setCustom(false); setError(""); }} />
          <span><strong>Готовый каталог</strong><small>Карточки уже собраны.</small></span>
        </label>
        <label className="source-pack">
          <input type="radio" name="source-selection" checked={custom}
            onChange={() => { setCustom(true); setError(""); }} />
          <span><strong>Свои источники</strong><small>Вставь ссылку или загрузи файл истории Telegram.</small></span>
        </label>
      </fieldset>}
      {custom && <div className="stack source-custom">
        {rows.map(({ id, username, file, title }, index) => <div className="source-entry" key={id}>
          <div className="source-row">
            <label>Ссылка или @username {rows.length > 1 && index + 1}
              <input value={username} autoCapitalize="none" spellCheck={false} placeholder="https://t.me/канал или @username" disabled={submitting}
                onChange={event => change(id, { username: event.target.value })} maxLength={100} />
            </label>
            {rows.length > 1 && <button type="button" className="button remove-source" aria-label={`Удалить источник ${index + 1}`}
              disabled={submitting} onClick={() => setRows(current => current.filter(row => row.id !== id))}>×</button>}
          </div>
          <details className="export-options" open={file || title || failedTelegram.has(username) ? true : undefined}>
            <summary>Загрузить историю Telegram-чата</summary>
            <p className="muted">Открой чат в Telegram Desktop → ⋮ → Экспорт истории чата. Выбери JSON и отключи медиа.</p>
            <p className="muted">{title ? `Загрузи файл «${title}» повторно.` : "Для загрузки файла поле ссылки можно оставить пустым."}</p>
            <p className="muted">Текст сообщений будет отправлен в NVIDIA для разбора.</p>
            <label className="export-field">Файл Telegram Desktop (.json, до 8 МБ)
              <input type="file" accept=".json,application/json" disabled={submitting}
                onChange={event => change(id, { file: event.target.files?.[0] })} />
            </label>
          </details>
        </div>)}
        {rows.length < 3 && <button type="button" className="button align-start" disabled={submitting} onClick={() => {
          setRows(current => [...current, { username: "", id: nextId }]);
          setNextId(nextId + 1);
        }}>+ Добавить источник</button>}
      </div>}
      {error && <p className="alert" role="alert">{error}</p>}
      {custom && !aiAvailable && <p className="muted">На стенде пока не настроена NVIDIA. Можно открыть готовую или учебную подборку.</p>}
      <button className="button primary wide" disabled={submitting || (custom && !aiAvailable)}>{submitting ? "Загрузка…" : prepared && !custom ? "Открыть подборку" : "Собрать подборку"} <span aria-hidden="true">→</span></button>
    </form>
    {demo && <div className="inline-buttons under-form">
      <button type="button" className="text-button" disabled={submitting} onClick={() => onStart({ demo: true })}>
        Попробовать на учебных публикациях
      </button>
    </div>}
  </Setup>;
}

function ProfileForm({ profile, tags, busy, onSave }: {
  profile: Profile; tags: Tag[]; busy: boolean;
  onSave: (value: Profile) => void;
}) {
  const [course, setCourse] = useState(profile.course);
  const [interests, setInterests] = useState(profile.interest_ids || []);
  const [preferredTypes, setPreferredTypes] = useState((profile.preferred_types || []).filter(type => type !== "learning"));
  const [preferredLevels, setPreferredLevels] = useState(profile.preferred_job_levels || []);
  const [error, setError] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!course || !tags.some(tag => interests.includes(tag.id))) {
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
    <p className="muted">Интересы и цель можно изменить в любой день.</p>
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
      <fieldset disabled={busy}>
        <legend>Что тебе интересно?</legend>
        <div className="chips">
          {tags.map(tag => <label className="choice" key={tag.id}>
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
      <button className="button primary wide" disabled={busy}>{busy ? "Сохраняем…" : "Сохранить интересы"} <span aria-hidden="true">→</span></button>
    </form>
  </Setup>;
}


function Picks({ daily, onSources }: { daily: Daily; onSources: () => void }) {
  const subtitle = {
    new: "Выбери источники, чтобы собрать подборку.",
    collecting: "Читаем Telegram и передаём публикации в NVIDIA…",
    interrupted: "Сбор прервался. Запусти его снова.",
    error: "Подборку не удалось собрать.",
    profile_needed: emptyProfileStatus,
    ready: daily.items.length ? "" : "Совпадений нет. Можно изменить интересы или источники.",
  }[daily.status];

  return <>
    <section className="picks-intro">
      <p className="eyebrow">{daily.demo ? "Учебная подборка" : "Твоя подборка"}</p>
      <h1>Вот что тебе подходит</h1>
      {subtitle && <p className="muted" role="status">{subtitle}</p>}
      {daily.report.filter(row => row.status === "error").map((row, index) => <p className="alert" key={index}>
        {row.source && <strong>{row.source.title || `${platforms[row.source.platform] || "Источник"} · ${row.source.username}`} — </strong>}
        {row.reason}
      </p>)}
    </section>
    <div className="picks-grid">{daily.items.map(item => <OpportunityCard key={item.id} item={item} />)}</div>
    {["error", "interrupted"].includes(daily.status) &&
      <button className="button" onClick={onSources}>Изменить источники или повторить сбор</button>}
  </>;
}

export function Student({ initialProfile, onLogout }: { initialProfile: Profile; onLogout: () => void }) {
  const [profile, setProfile] = useState(initialProfile);
  const [tags, setTags] = useState<Tag[]>([]);
  const [daily, setDaily] = useState<Daily>();
  const [view, setView] = useState<View>("loading");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([api<Tag[]>("/tags", options), api<Daily>("/student/daily", options)])
      .then(([availableTags, state]) => {
        setTags(availableTags);
        setDaily(state);
        setView(!state.profile_complete ? "profile" : state.status === "new" ? "sources" : "daily");
      })
      .catch(problem => { if (!controller.signal.aborted) setError(message(problem)); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (daily?.status !== "collecting") return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      api<Daily>("/student/daily", { signal: controller.signal }).then(setDaily)
        .catch(problem => { if (!controller.signal.aborted) setError(message(problem)); });
    }, 2000);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [daily]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await task(); } catch (problem) { setError(message(problem)); } finally { setBusy(false); }
  }

  function start(body: Collection) {
    void run(async () => {
      await api("/student/daily", { method: "POST", body: { ...body, retry: true } });
      setDaily(await api<Daily>("/student/daily"));
      setView("daily");
    });
  }

  function save(next: Profile) {
    void run(async () => {
      const updated = await api<{ profile: Profile }>("/profile/student", { method: "PUT", body: next });
      setProfile(updated.profile);
      setView("sources");
    });
  }

  function show(view: View) {
    setError("");
    setView(view);
  }

  return <>
    <Header><nav aria-label="Разделы" className="topnav">
      <button className="text-button" disabled={busy || !daily} onClick={() => show("profile")}>Интересы</button>
      <button className="text-button" disabled={busy || !profile.profile_complete} onClick={() => show("sources")}>Источники</button>
      {daily && daily.status !== "new" && <button className="text-button" disabled={busy || !profile.profile_complete}
        onClick={() => void run(async () => { setDaily(await api<Daily>("/student/daily")); setView("daily"); })}>Подборка</button>}
      <button className="text-button" onClick={onLogout}>Выйти</button>
    </nav></Header>
    <main className="container">
      {error && <p className="alert top-alert" role="alert">{error}</p>}
      {view === "loading" && !error && <p className="page-space" role="status">Загружаем настройки…</p>}
      {view === "loading" && error && <button className="button" onClick={() => window.location.reload()}>Повторить загрузку</button>}
      {view === "profile" && <ProfileForm profile={profile} tags={tags} busy={busy} onSave={save} />}
      {view === "sources" && daily && <SourcesForm saved={daily.sources} preset={daily.preset} demo={daily.demo_available}
        report={daily.report} aiAvailable={daily.ai_available} prepared={daily.prepared_available} busy={busy} onStart={start} />}
      {view === "daily" && daily && <Picks daily={daily} onSources={() => show("sources")} />}
    </main>
  </>;
}
