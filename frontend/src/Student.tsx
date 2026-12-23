import { TelegramSearch } from "./TelegramSearch";
import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, message, jobLevels, topics, types } from "./api";
import type { Collection, Daily, JobLevel, OpportunityType, Profile, Source, Tag } from "./api";
import { OpportunityCard } from "./OpportunityCard";
import { Header } from "./Header";

const telegram = (username: string): Source => ({ platform: "telegram", username });
const offeredTypes = (Object.keys(types) as OpportunityType[]).filter(type => type !== "learning");
const offeredLevels = Object.keys(jobLevels) as JobLevel[];
const emptyProfileStatus = "Выбери курс и хотя бы один интерес, чтобы получить персональную подборку.";
type View = "loading" | "sources" | "profile" | "daily";
type SourceRow = { username: string; id: number };

function hasSelectedTopic(profile: Profile, tags: Tag[]) {
  return tags.some(tag => profile.interest_ids.includes(tag.id));
}

function Setup({ step, children }: { step: "sources" | "profile"; children: ReactNode }) {
  return <div className="setup-grid">
    <aside className="setup-aside">
      <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
      <h1>Твоя IT-подборка</h1>
      <p className="muted">До трёх предложений для студентов вузов с объяснением, почему они тебе подходят.</p>
      <ol className="guide">
        <li aria-current={step === "sources" ? "step" : undefined}>Выбери источники</li>
        <li aria-current={step === "profile" ? "step" : undefined}>Укажи курс и интересы</li>
        <li>Открой подборку</li>
      </ol>
    </aside>
    <div>{children}</div>
  </div>;
}

function SourcesForm({ saved, aiAvailable, first, canRefresh, busy, onStart }: {
  saved: Source[]; aiAvailable: boolean; first: boolean; canRefresh: boolean;
  busy: boolean; onStart: (value: Collection) => void;
}) {
  const [rows, setRows] = useState<SourceRow[]>(() => (
    saved.length ? saved.map(({ username }, id) => ({ id, username })) : [{ id: 0, username: "" }]
  ));
  const [refresh, setRefresh] = useState(false);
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
    const sources = rows.map(row => telegram(row.username.trim())).filter(source => source.username);
    if (!sources.length) return setError("Выбери хотя бы один источник.");
    onStart({ sources, retry: refresh });
  }

  return <Setup step="sources">
    <h2>Где искать возможности?</h2>
    <p className="muted">Выбери до трёх публичных каналов или групп Telegram.{" "}{first ? "Пока ты заполняешь анкету, мы проверим свежие публикации." : "По твоим интересам найдём подходящие предложения."}</p>
    <form className="stack source-form" onSubmit={submit}>
      <div className="stack source-custom">
        <TelegramSearch selected={selected} full={!empty && rows.length >= 3} disabled={submitting} follow={follow} />
        <strong className="source-count">Мои источники <span>{new Set(selected.filter(Boolean)).size} из 3</span></strong>
        <small>Добавь канал из поиска или вставь ссылку ниже. Подписываться в Telegram не нужно.</small>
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
      </div>
      {error && <p className="alert" role="alert">{error}</p>}
      <small>Проверим до 60 последних сообщений в каждом источнике.</small>
      {canRefresh && <label className="refresh-option">
        <input type="checkbox" checked={refresh} disabled={busy} onChange={event => setRefresh(event.target.checked)} />
        Проверить те же источники заново. Это использует одну попытку на сегодня.
      </label>}
      {!aiAvailable && <p className="muted">Сейчас запустить поиск не получится. Попробуй немного позже.</p>}
      <button className="button primary wide" disabled={submitting || !aiAvailable}>{submitting ? "Начинаем поиск…" : first ? "Начать поиск и перейти к анкете" : "Собрать подборку"} <span aria-hidden="true">→</span></button>
    </form>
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
  const [interests, setInterests] = useState(() => profile.interest_ids.filter(id => tags.some(tag => tag.id === id)));
  const [kinds, setKinds] = useState<OpportunityType[]>(profile.preferred_types.filter(t => t !== "learning"));
  const [levels, setLevels] = useState(() => (profile.preferred_job_levels || []).filter(level => offeredLevels.includes(level)));
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [manual, setManual] = useState(false);
  const [notice, setNotice] = useState("");
  const suggest = step >= 3 && step <= 4 && !manual;
  const [last, setLast] = useState(JSON.stringify([goal, experience]));
  const total = kinds.includes("junior_job") ? 6 : 5;
  const questions = ["Что ты хочешь попробовать в ближайший месяц?",
    "Что ты уже делал по этой теме — хотя бы на паре или вне университета?",
    "На каком ты курсе?", "Что тебе интересно?", "Что хочешь найти?",
    "Вакансии какого уровня показывать в первую очередь?"];
  function toggle<T,>(all: T[], value: T): T[] {
    return all.includes(value) ? all.filter(element => element !== value) : [...all, value];
  }
  function next() {
    if (step === total) {
      onSave({ goal, experience, course, interest_ids: interests, preferred_types: kinds,
        preferred_job_levels: total === 6 ? levels : [], profile_complete: true });
      return;
    }
    setStep(step + 1);
  }

  useEffect(() => {
    const key = JSON.stringify([goal, experience]);
    if (!suggest || last === key) return;
    const controller = new AbortController();
    setSuggestions([]);
    if (!profile.profile_complete) setInterests([]);
    if (!goal.trim() && !experience.trim()) {
      setNotice("");
      setLast(key);
      return;
    }
    setNotice("Ищем подходящие темы. Можно выбирать уже сейчас.");
    api<{ topics: string[] }>("/profile/suggest", {
      method: "POST", body: { goal, experience }, signal: controller.signal,
    }).then(result => {
      if (controller.signal.aborted) return;
      const matches = tags.filter(t => result.topics.includes(t.code));
      setSuggestions(matches.map(t => t.code));
      if (!profile.profile_complete) setInterests(matches.map(t => t.id));
      setNotice(matches.length ? "По твоим ответам подходят" : "");
      setLast(key);
    }).catch(() => {
      if (!controller.signal.aborted) setNotice("Выбери интересы вручную.");
    });
    return () => controller.abort();
  }, [suggest, goal, experience, last, tags, profile.profile_complete]);

  const visible = tags.filter(tag => (topics[tag.code] + " " + tag.code).toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => Number(suggestions.includes(b.code)) - Number(suggestions.includes(a.code)));
  return <Setup step="profile">
    <section className="wizard stack">
      <div className="step-track" aria-hidden="true">{questions.slice(0, total).map((question, i) =>
        <i key={question} className={i < step ? "done" : ""} />)}</div>
      <small>Вопрос {step} из {total}</small>
      <h2 aria-live="polite">{questions[step - 1]}</h2>
      {step <= 2 && <>
        <textarea key={step} rows={4} maxLength={500} aria-label={questions[step - 1]}
          value={step === 1 ? goal : experience} placeholder="Ответ в свободной форме"
          onChange={event => (step === 1 ? setGoal : setExperience)(event.target.value)} />
        <small>{step === 1 ? "Например, выложить свой сайт или обучить первую модель." : "Можно ответить «Пока ничего, хочу попробовать»."}</small>
        <small>Можно пропустить. Не указывай личные данные.</small>
      </>}
      {step === 3 && <div className="chips">{[1,2,3,4,5,6].map(year =>
        <button key={year} className="pick" aria-pressed={course === year} onClick={() => setCourse(year)}>{year} курс</button>)}</div>}
      {step === 4 && <>
        {notice && <small>{notice} {suggestions.map(code => topics[code]).join(" · ")}</small>}
        <input type="search" aria-label="Поиск интересов" placeholder="Найди тему" value={query} onChange={e => setQuery(e.target.value)} />
        <strong>Выбрано {interests.length} · Нажми на тег, чтобы изменить выбор</strong>
        <div className="chips topic-cloud">{visible.map(tag =>
          <button key={tag.id} className="pick" aria-pressed={interests.includes(tag.id)}
            onClick={() => { setManual(true); setNotice(""); setInterests(toggle(interests, tag.id)); }}>#{topics[tag.code]}</button>)}
          {!visible.length && <small>Попробуй другое название.</small>}</div>
      </>}
      {step === 5 && <>
        <small>Покажем только выбранные типы. Пропусти, если подходят все.</small>
        <div className="chips">{offeredTypes.map(type =>
          <button key={type} className="pick" aria-pressed={kinds.includes(type)} onClick={() => setKinds(toggle(kinds, type))}>{types[type]}</button>)}</div>
      </>}
      {step === 6 && <div className="chips">
        <button className="pick" aria-pressed={!levels.length} onClick={() => setLevels([])}>Все доступные</button>
        {offeredLevels.map(level =>
          <button key={level} className="pick" aria-pressed={levels.includes(level)} onClick={() => setLevels(toggle(levels, level))}>{jobLevels[level]}</button>)}
      </div>}
      <div className="step-nav">
        {step > 1 && <button className="button" disabled={busy} onClick={() => setStep(step - 1)}>Назад</button>}
        <button className="button primary" disabled={busy || (step === 3 && !course) || (step === 4 && !interests.length)}
          onClick={next}>{busy ? "Сохраняем…" : step === total ? "Показать подборку" : "Далее →"}</button>
      </div>
    </section>
  </Setup>;
}

function Picks({ daily, onSources, onProfile }: {
  daily: Daily; onSources: () => void; onProfile: () => void;
}) {
  const waiting = daily.status === "collecting";
  const empty = daily.status === "ready" && !daily.items.length;
  const emptyDetail = {
    sources: "В этих источниках не нашли открытых IT-предложений для студентов вузов. Попробуй добавить другой канал.",
    expired: "Сроки участия уже прошли. Проверь новые публикации или добавь другой канал.",
    course: "У найденных предложений есть ограничения по курсу. Попробуй добавить другой канал.",
    topics: "Для твоего курса есть предложения по другим темам. Добавь интересы или выбери другой канал.",
    types: "Есть совпадения по курсу и интересам, но другого вида. Расширь выбор в вопросе «Что хочешь найти?».",
    levels: "Подходящие вакансии не прошли фильтр по уровню. Попробуй выбрать «Все доступные».",
  }[daily.empty_reason ?? "sources"];
  const partial = daily.status === "ready" && daily.report.some(row => row.status === "error");
  const unavailable = daily.report.flatMap(row =>
    row.status === "error" && row.source ? ["@" + row.source.username] : []);
  const [title, detail] = {
    new: ["Начни с источников", "Добавь каналы, в которых искать предложения."],
    collecting: ["Ищем совпадения", "Проверяем условия участия и сверяем их с твоими интересами. Результаты появятся здесь автоматически."],
    interrupted: ["Поиск прервался", "Мы сохранили твои источники. Запусти поиск ещё раз."],
    error: ["Не удалось собрать подборку", "Проверь ссылки на каналы или повтори поиск чуть позже."],
    profile_needed: ["Расскажи о себе", emptyProfileStatus],
    ready: empty
      ? ["Пока нет совпадений", emptyDetail]
      : ["Подходит тебе", "Открой объявление, чтобы уточнить детали и подать заявку."],
  }[daily.status];

  return <>
    <section className="picks-intro" role="status">
      <p className="eyebrow">Моя подборка · {new Date(daily.day).toLocaleDateString("ru-RU", {
        day: "numeric", month: "long", timeZone: "Europe/Moscow",
      })}</p>
      <h1>{title}</h1>
      <p className="muted">{detail}</p>
      {waiting && <div className="search-track" aria-hidden="true" />}
      {unavailable.length > 0 && <p className="source-warnings">Не удалось прочитать {unavailable.join(", ")}.</p>}
      {partial && !unavailable.length && <p className="source-warnings">Часть публикаций пока недоступна. Можно повторить поиск позже.</p>}
    </section>
    {daily.items.length > 0 && <div className="picks-grid">
      {daily.items.map(item => <OpportunityCard key={item.id} item={item} />)}
    </div>}
    {!waiting && (partial || !daily.items.length) && <div className="inline-buttons">
      {daily.status !== "profile_needed" && <button className="button primary" onClick={onSources}>
        {empty || daily.status === "new" ? "Выбрать источники" : "Проверить источники и повторить"}
      </button>}
      {(empty || daily.status === "profile_needed") && <button className="button" onClick={onProfile}>Изменить интересы</button>}
    </div>}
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
    Promise.all([api<Tag[]>("/tags?it_only=true", options), api<Daily>("/student/daily", options)])
      .then(([availableTags, state]) => {
        setTags(availableTags);
        const hasInterest = hasSelectedTopic(initialProfile, availableTags);
        setDaily(state);
        setView(state.status === "new" ? "sources" : state.profile_complete && hasInterest ? "daily" : "profile");
      })
      .catch(problem => { if (!controller.signal.aborted) setError(message(problem)); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (view !== "daily" || busy || daily?.status !== "collecting") return;
    const controller = new AbortController();
    let timer = window.setTimeout(refresh, 2000);
    async function refresh() {
      try {
        const state = await api<Daily>("/student/daily", { signal: controller.signal });
        if (controller.signal.aborted) return;
        setDaily(state);
        setError("");
      } catch {
        if (controller.signal.aborted) return;
        setError("Связь прервалась. Через несколько секунд проверим подборку снова.");
        timer = window.setTimeout(refresh, 5000);
      }
    }
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [daily, view, busy]);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await task(); } catch (problem) { setError(message(problem)); } finally { setBusy(false); }
  }

  function start(body: Collection) {
    void run(async () => {
      const retry = body.retry || daily?.status === "interrupted" || daily?.report.some(row => row.status === "error");
      await api("/student/daily", { method: "POST", body: { ...body, retry } });
      if (!profile.profile_complete || !hasSelectedTopic(profile, tags)) {
        setView("profile");
        return;
      }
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
      setView(refreshed.status === "new" ? "sources" : "daily");
    });
  }

  function show(view: View) {
    setError("");
    setView(view);
  }

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [view]);

  return <>
    <Header><nav aria-label="Разделы" className="topnav">
      {profile.profile_complete && daily && <>
        {daily.status !== "new" && <button className="text-button" disabled={busy}
          aria-current={view === "daily" ? "page" : undefined}
          onClick={() => void run(async () => { setDaily(await api<Daily>("/student/daily")); setView("daily"); })}>Подборка</button>}
        <button className="text-button" disabled={busy} aria-current={view === "sources" ? "page" : undefined}
          onClick={() => show("sources")}>Источники</button>
        <button className="text-button" disabled={busy} aria-current={view === "profile" ? "page" : undefined}
          onClick={() => show("profile")}>Интересы</button>
      </>}
      <button className="text-button" onClick={onLogout}>Выйти</button>
    </nav></Header>
    <main className="container">
      {error && <p className="alert top-alert" role="alert">{error}</p>}
      {view === "loading" && !error && <p className="page-space" role="status">Загружаем настройки…</p>}
      {view === "loading" && error && <button className="button" onClick={() => window.location.reload()}>Повторить загрузку</button>}
      {view === "profile" && <ProfileForm profile={profile} tags={tags} busy={busy} onSave={save} />}
      {view === "sources" && daily && <SourcesForm saved={daily.sources}
        first={!profile.profile_complete} canRefresh={daily.status === "ready" && !daily.report.some(row => row.status === "error")}
        aiAvailable={daily.ai_available} busy={busy} onStart={start} />}
      {view === "daily" && daily && <Picks daily={daily} onProfile={() => show("profile")} onSources={() => show("sources")} />}
    </main>
  </>;
}
