import { TelegramSearch } from "./TelegramSearch";
import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, message, jobLevels, platforms, topics, types } from "./api";
import type { Collection, Daily, JobLevel, OpportunityType, Profile, Source, Tag } from "./api";
import { OpportunityCard } from "./OpportunityCard";
import { Header } from "./Header";

const telegram = (username: string): Source => ({ platform: "telegram", username });
const offeredTypes = (Object.keys(types) as OpportunityType[]).filter(type => type !== "learning");
const emptyProfileStatus = "Выбери курс и хотя бы один интерес, чтобы получить персональную подборку.";
type View = "loading" | "sources" | "profile" | "daily";
type SourceRow = { username: string; id: number };

function Setup({ step, children }: { step: "sources" | "profile"; children: ReactNode }) {
  return <div className="setup-grid">
    <aside className="setup-aside">
      <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
      <h1>Твой следующий шаг</h1>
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

function SourcesForm({ saved, preset, demo, aiAvailable, prepared, busy, onStart }: {
  saved: Source[]; preset: Daily["preset"]; demo: boolean; aiAvailable: boolean;
  prepared: boolean; busy: boolean; onStart: (value: Collection) => void;
}) {
  const active = preset ? [] : saved;
  const [custom, setCustom] = useState(active.length > 0 || !prepared);
  const [rows, setRows] = useState<SourceRow[]>(() => (
    active.length ? active.map(({ username }, id) => ({ id, username })) : [{ id: 0, username: "" }]
  ));
  const submitting = busy;
  const [nextId, setNextId] = useState(rows.length);
  const [error, setError] = useState("");

  const selected = rows.map(row => row.username.trim().toLowerCase().replace(/\/$/, "").split("/").pop()!.replace(/^@/, ""));
  const empty = rows.find(row => !row.username.trim());
  function follow(username: string) {
    if (selected.includes(username)) return;
    if (empty) change(empty.id, { username });
    else if (rows.length < 3) {
      setRows(current => [...current, { username, id: nextId }]);
      setNextId(nextId + 1);
    }
    setError("");
  }

  function change(id: number, patch: Partial<SourceRow>) {
    setRows(current => current.map(row => row.id === id ? { ...row, ...patch } : row));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (!custom) {
      onStart({ preset: "default" });
      return;
    }
    const sources = rows.map(row => telegram(row.username.trim())).filter(source => source.username);
    if (!sources.length) return setError("Выбери хотя бы один источник.");
    onStart({ sources });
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
          <span><strong>Свои источники</strong><small>Найди канал или группу Telegram.</small></span>
        </label>
      </fieldset>}
      {custom && <div className="stack source-custom">
        <TelegramSearch selected={selected} full={!empty && rows.length >= 3} disabled={submitting} follow={follow} />
        <strong>Мои источники</strong>
        <small>Нажми Follow или вставь ссылку вручную. До трёх источников по 60 сообщений. MyUni сохранит выбор и отправит отобранные тексты в NVIDIA.</small>
        {rows.map(({ id, username }, index) => <div className="source-entry" key={id}>
          <div className="source-row">
            <label>Ссылка или @username {rows.length > 1 && index + 1}
              <input value={username} autoCapitalize="none" spellCheck={false} placeholder="https://t.me/канал или @username" disabled={submitting}
                onChange={event => change(id, { username: event.target.value })} maxLength={100} />
            </label>
            {(rows.length > 1 || username) && <button type="button" className="button remove-source" aria-label={`Удалить источник ${index + 1}`}
              disabled={submitting} onClick={() => {
                setRows(current => current.length === 1 ? [{ id: nextId, username: "" }] : current.filter(row => row.id !== id));
                setNextId(nextId + 1);
              }}>×</button>}
          </div>
        </div>)}
        {rows.length < 3 && <button type="button" className="button align-start" disabled={submitting} onClick={() => {
          setRows(current => [...current, { username: "", id: nextId }]);
          setNextId(nextId + 1);
        }}>+ Добавить источник</button>}
      </div>}
      {error && <p className="alert" role="alert">{error}</p>}
      {custom && !aiAvailable && <p className="muted">Для сбора нужен ключ NVIDIA_API_KEY. После настройки перезапусти сервер.</p>}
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
  const [step, setStep] = useState(1);
  const [goal, setGoal] = useState(profile.goal || "");
  const [experience, setExperience] = useState(profile.experience || "");
  const [course, setCourse] = useState(profile.course);
  const [interests, setInterests] = useState(profile.interest_ids || []);
  const [kinds, setKinds] = useState<OpportunityType[]>(profile.preferred_types.filter(t => t !== "learning"));
  const [levels, setLevels] = useState(profile.preferred_job_levels || []);
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [manual, setManual] = useState(false);
  const [notice, setNotice] = useState("");
  const [thinking, setThinking] = useState(false);
  const [last, setLast] = useState(JSON.stringify([goal, experience]));
  const total = kinds.includes("junior_job") ? 6 : 5;
  const questions = ["Что ты хочешь попробовать в ближайший месяц?",
    "Что ты уже делал по этой теме — хотя бы на паре или вне университета?",
    "На каком ты курсе?", "Что тебе интересно?", "Что хочешь найти?",
    "Вакансии какого уровня тебе показывать?"];
  function toggle<T,>(all: T[], value: T): T[] {
    return all.includes(value) ? all.filter(element => element !== value) : [...all, value];
  }
  async function next() {
    if (step === total) {
      onSave({ goal, experience, course, interest_ids: interests, preferred_types: kinds,
        preferred_job_levels: total === 6 ? levels : [], profile_complete: true });
      return;
    }
    const key = JSON.stringify([goal, experience]);
    if (step === 3 && last !== key) {
      setThinking(true);
      setSuggestions([]);
      setNotice("");
      try {
        if (!profile.profile_complete && !manual) setInterests([]);
        if (goal.trim() || experience.trim()) {
          const result = await api<{ topics: string[]; method: string }>("/profile/suggest",
            { method: "POST", body: { goal, experience } });
          const ids = tags.filter(t => result.topics.includes(t.code)).map(t => t.id);
          setSuggestions(result.topics);
          if (!profile.profile_complete && !manual) setInterests(ids);
          setNotice(result.method === "ai" ? "Подсказки ИИ по твоим ответам" : "Подсказки по ключевым словам");
        }
        setLast(key);
      } catch {
        setNotice("Подсказки недоступны. Выбери интересы вручную.");
      } finally { setThinking(false); }
    }
    setStep(step + 1);
  }
  const visible = tags.filter(tag => (topics[tag.code] + " " + tag.code).toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => Number(suggestions.includes(b.code)) - Number(suggestions.includes(a.code)));
  return <Setup step="profile">
    <section className="wizard stack" aria-busy={thinking}>
      <div className="step-track" aria-hidden="true">{questions.slice(0, total).map((question, i) =>
        <i key={question} className={i < step ? "done" : ""} />)}</div>
      <small>Шаг {step} из {total}</small>
      <h2 aria-live="polite">{questions[step - 1]}</h2>
      {step <= 2 && <>
        <textarea key={step} rows={4} maxLength={500} aria-label={questions[step - 1]}
          value={step === 1 ? goal : experience} placeholder="Ответ в свободной форме"
          onChange={event => (step === 1 ? setGoal : setExperience)(event.target.value)} />
        <small>{step === 1 ? "Например, провести первое интервью или выложить свой сайт." : "Можно ответить «Пока ничего, хочу попробовать»."}</small>
        <small>Можно пропустить. Ответы сохранятся в профиле и будут переданы NVIDIA для подсказок. Не указывай личные данные.</small>
      </>}
      {step === 3 && <div className="chips">{[1,2,3,4,5,6].map(year =>
        <button key={year} className="pick" aria-pressed={course === year} disabled={thinking} onClick={() => setCourse(year)}>{year} курс</button>)}</div>}
      {step === 4 && <>
        {notice && <small>{notice} {suggestions.map(code => topics[code]).join(" · ")}</small>}
        <input type="search" aria-label="Поиск интересов" placeholder="Найди тему" value={query} onChange={e => setQuery(e.target.value)} />
        <strong>Выбрано {interests.length} · Нажми на тег, чтобы изменить выбор</strong>
        <div className="chips topic-cloud">{visible.map(tag =>
          <button key={tag.id} className="pick" aria-pressed={interests.includes(tag.id)}
            onClick={() => { setManual(true); setInterests(toggle(interests, tag.id)); }}>#{topics[tag.code]}</button>)}
          {!visible.length && <small>Попробуй другое название.</small>}</div>
      </>}
      {step === 5 && <>
        <small>Покажем только выбранные типы. Пропусти, если подходят все.</small>
        <div className="chips">{offeredTypes.map(type =>
          <button key={type} className="pick" aria-pressed={kinds.includes(type)} onClick={() => setKinds(toggle(kinds, type))}>{types[type]}</button>)}</div>
      </>}
      {step === 6 && <div className="chips">
        <button className="pick" aria-pressed={!levels.length} onClick={() => setLevels([])}>Любой уровень</button>
        {(Object.keys(jobLevels) as JobLevel[]).map(level =>
          <button key={level} className="pick" aria-pressed={levels.includes(level)} onClick={() => setLevels(toggle(levels, level))}>{jobLevels[level]}</button>)}
      </div>}
      <div className="step-nav">
        {step > 1 && <button className="button" disabled={busy || thinking} onClick={() => setStep(step - 1)}>Назад</button>}
        <button className="button primary" disabled={busy || thinking || (step === 3 && !course) || (step === 4 && !interests.length)}
          onClick={next}>{thinking ? "Подбираем теги…" : busy ? "Сохраняем…" : step === total ? "Сохранить интересы" : "Далее →"}</button>
      </div>
    </section>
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
      {daily.report.map((row, i) => row.status === "ok" && row.cards !== undefined &&
        <p className="muted" key={i}>Публикаций: {row.received} · Из кэша: {row.cached} · Отсеяно до ИИ: {row.outcomes?.filtered || 0} · Без предложения: {row.outcomes?.no_card || 0} · Без подтверждения темы: {row.outcomes?.no_topic_evidence || 0} · Истекли: {row.outcomes?.expired || 0} · Без ссылки: {row.outcomes?.no_verified_link || 0} · Ошибок: {row.missing} · До фильтров: {row.cards} · Показано: {daily.items.length}</p>)}
      {daily.report.filter(row => row.status === "error").map((row, index) => <p className="alert" key={index}>
        {row.source && <strong>{row.source.title || `${platforms[row.source.platform] || "Источник"} · ${row.source.username}`} — </strong>}
        {row.reason}
      </p>)}
    </section>
    <div className="picks-grid">{daily.items.map(item => <OpportunityCard key={item.id} item={item} />)}</div>
    {(["error", "interrupted"].includes(daily.status) || daily.report.some(row => row.status === "error")) &&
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
      const refreshed = await api<Daily>("/student/daily");
      setDaily(refreshed);
      setView(refreshed.status === "ready" ? "daily" : "sources");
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
        aiAvailable={daily.ai_available} prepared={daily.prepared_available} busy={busy} onStart={start} />}
      {view === "daily" && daily && <Picks daily={daily} onSources={() => show("sources")} />}
    </main>
  </>;
}
