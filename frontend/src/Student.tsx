import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, message, platforms, topics, types } from "./api";
import type { Collection, Daily, Opportunity, OpportunityType, Platform, Profile, Source, Tag } from "./api";
import { OpportunityCard } from "./OpportunityCard";
import { Header } from "./Header";

const catalogPageSize = 20;
const rksiUrl = "https://rksi.ru/umirhack2026";
const newSource = (): Source => ({ platform: "telegram", username: "" });
const emptyProfileStatus = "Выбери курс и хотя бы один интерес, чтобы получить персональную подборку.";
type View = "loading" | "sources" | "profile" | "daily" | "catalog";

function Setup({ step, children }: { step: "sources" | "profile"; children: ReactNode }) {
  return <div className="setup-grid">
    <aside className="setup-aside">
      <p className="eyebrow">ДГТУ · Ростов-на-Дону</p>
      <h1>Твой следующий шаг в IT</h1>
      <p className="muted">Из выбранных источников сервис соберёт до трёх возможностей по твоему профилю.</p>
      <ol className="guide">
        <li aria-current={step === "sources" ? "step" : undefined}>Добавь источники</li>
        <li aria-current={step === "profile" ? "step" : undefined}>Укажи курс и интересы</li>
        <li>Открой подборку</li>
      </ol>
    </aside>
    <div>{children}</div>
  </div>;
}

function SourcesForm({ saved, demo, busy, onStart }: {
  saved: Source[]; demo: boolean; busy: boolean; onStart: (value: Collection) => void;
}) {
  const [rows, setRows] = useState(() => (saved.length ? saved : [newSource()]).map((row, id) => ({ ...row, id })));
  const [nextId, setNextId] = useState(rows.length);
  const [error, setError] = useState("");

  function change(id: number, patch: Partial<Source>) {
    setRows(rows.map(row => row.id === id ? { ...row, ...patch } : row));
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const sources = rows.map(({ platform, username }) => ({ platform, username: username.trim() }))
      .filter(row => row.username);
    if (!sources.length) {
      setError("Добавь хотя бы один источник.");
      return;
    }
    setError("");
    onStart({ sources });
  }

  return <Setup step="sources">
    <h2>Где искать?</h2>
    <p className="muted">Добавь до трёх публичных источников. Подойдут username или ссылки на Telegram и VK.</p>
    <form className="stack source-form" onSubmit={submit}>
      {rows.map(({ id, platform, username }, index) => <div className="source-row" key={id}>
        <label>Площадка {index + 1}
          <select value={platform} disabled={busy} onChange={event => {
            const next = event.target.value as Platform;
            change(id, { platform: next, username: next === "website" ? rksiUrl : "" });
          }}>
            {Object.entries(platforms).map(([key, title]) => <option key={key} value={key}>{title}</option>)}
          </select>
        </label>
        <label>Username или ссылка
          <input value={username} placeholder="@username" readOnly={platform === "website"} disabled={busy}
            onChange={event => change(id, { username: event.target.value })} maxLength={100} />
        </label>
        {rows.length > 1 && <button type="button" className="button remove-source" aria-label={`Удалить источник ${index + 1}`}
          disabled={busy} onClick={() => setRows(rows.filter(row => row.id !== id))}>×</button>}
      </div>)}
      {error && <p className="alert" role="alert">{error}</p>}
      {rows.length < 3 && <button type="button" className="button align-start" disabled={busy} onClick={() => {
        setRows([...rows, { ...newSource(), id: nextId }]);
        setNextId(nextId + 1);
      }}>+ Добавить источник</button>}
      <button className="button primary wide" disabled={busy}>{busy ? "Запускаем сбор…" : "Собрать публикации"} <span aria-hidden="true">→</span></button>
    </form>
    {demo && <button type="button" className="text-button under-form" disabled={busy} onClick={() => onStart({ demo: true })}>
      Попробовать на учебных публикациях
    </button>}
  </Setup>;
}

function ProfileForm({ profile, tags, busy, collecting, onSave }: {
  profile: Profile; tags: Tag[]; busy: boolean; collecting: boolean; onSave: (value: Profile) => void;
}) {
  const [course, setCourse] = useState(profile.course);
  const [interests, setInterests] = useState(profile.interest_ids || []);
  const [preferredTypes, setPreferredTypes] = useState(profile.preferred_types || []);
  const [error, setError] = useState("");
  const visibleTags = tags.filter(tag => Object.hasOwn(topics, tag.code));

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!course || !visibleTags.some(tag => interests.includes(tag.id))) {
      setError(emptyProfileStatus);
      return;
    }
    setError("");
    onSave({ course, interest_ids: interests, preferred_types: preferredTypes, profile_complete: true });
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
          {(Object.keys(types) as OpportunityType[]).map(type => <label className="choice" key={type}>
            <input type="checkbox" checked={preferredTypes.includes(type)} onChange={() => setPreferredTypes(toggle(preferredTypes, type))} />
            <span>{types[type]}</span>
          </label>)}
        </div>
      </fieldset>
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="button primary wide" disabled={busy}>{busy ? "Сохраняем…" : "Сохранить и открыть подборку"} <span aria-hidden="true">→</span></button>
    </form>
  </Setup>;
}

function dateLabel(day: string) {
  return new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" })
    .format(new Date(day + "T12:00:00Z"));
}

function Picks({ daily, profile, tags, busy, onEdit, onRetry, onCatalog }: {
  daily: Daily; profile: Profile; tags: Tag[]; busy: boolean; onEdit: () => void; onRetry: () => void; onCatalog: () => void;
}) {
  const failures = daily.report.filter(item => item.status === "error");
  const selectedTopics = tags.filter(tag => profile.interest_ids.includes(tag.id) && Object.hasOwn(topics, tag.code));
  const subtitle = {
    new: "Запускаем сбор публикаций…",
    collecting: "Читаем публикации и проверяем совпадения с твоим профилем…",
    interrupted: "Сбор прервался. Попробуй запустить его снова.",
    error: "Не удалось прочитать выбранные источники.",
    profile_needed: emptyProfileStatus,
    ready: daily.items.length ? "Из твоих источников, по твоим интересам."
      : "Сегодня в этих источниках подходящих возможностей не нашлось.",
  }[daily.status];

  return <>
    <section className="picks-intro">
      <div className="context"><span className="eyebrow">{daily.demo ? "Учебная подборка" : "Твоя подборка"}</span>
        <time dateTime={daily.day}>{dateLabel(daily.day)}</time></div>
      <div className="heading-row">
        <h1>Вот что тебе подходит</h1>
        {profile.profile_complete && <button type="button" className="button" onClick={onEdit}>← Изменить интересы</button>}
      </div>
      <p className="muted" role="status">{subtitle}</p>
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
    <div className="picks-grid">{daily.items.map((item, index) => <OpportunityCard key={item.id} item={item} index={index} daily />)}</div>
    <div className="page-actions">
      {(daily.status === "interrupted" || failures.length > 0) && <button className="button" disabled={busy} onClick={onRetry}>Повторить сбор</button>}
      {daily.status === "ready" && <button className="text-button" onClick={onCatalog}>Посмотреть полный каталог</button>}
    </div>
  </>;
}

export function Student({ initialProfile, onLogout }: { initialProfile: Profile; onLogout: () => void }) {
  const [profile, setProfile] = useState(initialProfile);
  const [tags, setTags] = useState<Tag[]>([]);
  const [daily, setDaily] = useState<Daily>();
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
      const [reference, state] = await Promise.all([
        api<Tag[]>("/tags", { signal }), api<Daily>("/student/daily", { signal }),
      ]);
      if (signal.aborted) return;
      setTags(reference);
      await resumeDay(state, signal);
    }
    enter().catch(problem => { if (!signal.aborted) setError(message(problem)); });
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
      const { course, interest_ids, preferred_types } = next;
      const updated = await api<{ profile: Profile }>("/profile/student", {
        method: "PUT", body: { course, interest_ids, preferred_types },
      });
      setProfile(updated.profile);
      showDay(await api<Daily>("/student/daily"));
    });
  }

  async function resumeDay(state: Daily, signal?: AbortSignal) {
    const saved = state.demo && state.demo_available ? { demo: true }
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

  return <>
    <Header><nav aria-label="Разделы" className="topnav">
      <button className="text-button" aria-current={view === "sources" ? "page" : undefined} disabled={busy}
        onClick={() => { setError(""); setView("sources"); }}>Источники</button>
      {daily && daily.status !== "new" && <button className="text-button" aria-current={view === "daily" ? "page" : undefined}
        disabled={busy} onClick={refresh}>Подборка</button>}
      <button className="text-button" onClick={onLogout}>Выйти</button>
    </nav></Header>
    <main className="container">
      {error && <p className="alert top-alert" role="alert">{error}</p>}
      {view === "loading" && !error && <p className="page-space" role="status">Загружаем настройки…</p>}
      {view === "loading" && error && <button className="button" onClick={() => window.location.reload()}>Повторить загрузку</button>}
      {view === "sources" && <SourcesForm saved={daily?.sources || []} demo={daily?.demo_available ?? false} busy={busy} onStart={start} />}
      {view === "profile" && <ProfileForm profile={profile} tags={tags} busy={busy}
        collecting={daily?.status === "collecting"} onSave={save} />}
      {view === "daily" && daily && <Picks daily={daily} profile={profile} tags={tags} busy={busy}
        onEdit={() => { setError(""); setView("profile"); }}
        onRetry={() => start(daily.demo ? { demo: true, retry: true } : { sources: daily.sources, retry: true })}
        onCatalog={() => setView("catalog")} />}
      {view === "catalog" && <Catalog onBack={refresh} />}
    </main>
  </>;
}

function Catalog({ onBack }: { onBack: () => void }) {
  const [items, setItems] = useState<Opportunity[]>([]);
  const [mode, setMode] = useState<"all" | "personalized">("all");
  const [more, setMore] = useState(true);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  async function load(offset: number, signal?: AbortSignal) {
    setBusy(true);
    setError("");
    try {
      const page = await api<{ items: Opportunity[] }>(
        `/opportunities?view=${mode}&limit=${catalogPageSize}&offset=${offset}`, { signal },
      );
      if (!signal?.aborted) {
        setItems(previous => offset ? [...previous, ...page.items] : page.items);
        setMore(page.items.length === catalogPageSize);
      }
    } catch (problem) {
      if (!signal?.aborted) setError(message(problem));
    } finally {
      if (!signal?.aborted) setBusy(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void load(0, controller.signal);
    return () => controller.abort();
  }, [mode]);

  return <section className="page-space">
    <button className="text-button" type="button" onClick={onBack}>← К подборке</button>
    <h1>Каталог возможностей</h1>
    <div className="inline-buttons catalog-modes">
      <button className="button" aria-pressed={mode === "all"} disabled={busy} onClick={() => setMode("all")}>Все возможности</button>
      <button className="button" aria-pressed={mode === "personalized"} disabled={busy} onClick={() => setMode("personalized")}>По моим интересам</button>
    </div>
    {error && <p role="alert" className="alert">{error}</p>}
    {!items.length && !busy && !error && <p className="muted">Пока нет актуальных предложений.</p>}
    <div className="catalog-list">{items.map((item, index) => <OpportunityCard key={item.id} item={item} index={index} />)}</div>
    <div className="page-actions">
      {busy && <p role="status">Загружаем каталог…</p>}
      {!busy && (more || error) && <button className="button" onClick={() => void load(items.length)}>
        {error ? "Повторить" : "Показать ещё"}
      </button>}
    </div>
  </section>;
}
