import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, jobLevels, message, safeUrl, topics, types } from "./api";
import type { Feedback, Opportunity, Reaction } from "./api";

const formats = { online: "Онлайн", onsite: "Очно", hybrid: "Гибрид", unknown: "" };
const reasons = ["Не моя тема", "Не подходит время", "Не подходит место", "Уже видел"];

function deadlineLabel(value: string) {
  const endOfDay = value.endsWith("23:59:59+03:00");
  return "До " + new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "long",
    timeZone: "Europe/Moscow",
    timeStyle: endOfDay ? undefined : "short",
  }).format(new Date(value)) + (endOfDay ? "" : " МСК");
}

function sendReaction(id: number, kind: Reaction, reason?: string) {
  return api("/student/daily/feedback", {
    method: "POST", keepalive: true, body: { raw_id: id, kind, reason },
  });
}

function CardFeedback({ item }: { item: Opportunity }) {
  const [feedback, setFeedback] = useState<Feedback | null | undefined>(item.feedback);
  const [showReason, setShowReason] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => setFeedback(item.feedback), [item.feedback]);

  async function react(kind: Feedback, note?: string) {
    setBusy(true);
    setError("");
    try {
      await sendReaction(item.id, kind, note);
      setFeedback(kind);
      setShowReason(false);
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void react("dismissed", reason.trim());
  }

  return <div className="feedback">
    <div className="feedback-actions">
      <button className="text-button" type="button" aria-expanded={showReason} disabled={busy} onClick={() => setShowReason(!showReason)}>
        Неинтересно
      </button>
      <button className="text-button" type="button" aria-pressed={feedback === "applied"} disabled={busy}
        onClick={() => void react("applied")}>Откликнулся</button>
    </div>
    {showReason && <form className="stack reason-form" onSubmit={save}>
      <label>Почему не подходит? <small>Необязательно</small>
        <input name="reason" value={reason} onChange={event => setReason(event.target.value)} maxLength={300} list={`reasons-${item.id}`} />
      </label>
      <datalist id={`reasons-${item.id}`}>{reasons.map(option => <option value={option} key={option} />)}</datalist>
      <div className="inline-buttons">
        <button className="button" disabled={busy}>Сохранить</button>
        <button type="button" className="text-button" onClick={() => setShowReason(false)}>Отмена</button>
      </div>
    </form>}
    {error && <p className="alert" role="alert">{error}</p>}
    {feedback && <p className="reaction-label" role="status">{feedback === "applied" ? "Отклик отмечен" : "Отмечено как неинтересное"}</p>}
  </div>;
}

export function OpportunityCard({ item, mode = "daily" }: { item: Opportunity; mode?: "daily" | "catalog" }) {
  const opened = useRef(false);
  const primaryUrl = safeUrl(item.action_url);
  const original = safeUrl(item.source_url);
  const url = primaryUrl || original;
  const type = item.type ? types[item.type] : "Возможность";
  const place = [formats[item.format], item.city].filter(Boolean).join(" · ");
  const course = item.courses.length ? `Курс: ${item.courses.join(", ")}` : "";
  const interestCodes = item.match_reasons.flatMap(reason => {
    const topic = reason.match(/^По интересу (\w+)$/)?.[1];
    return topic && topics[topic] ? [topic] : [];
  });
  const interests = interestCodes.map(topic => topics[topic]);
  const preferred = item.match_reasons.includes("Вы выбрали этот тип возможности");
  const shortConditions = item.conditions.length <= 85 ? item.conditions : "";
  const detailedConditions = shortConditions ? "" : item.conditions;
  const hasDetails = Boolean(detailedConditions || item.contact || item.faculties.length || item.programs.length);

  function trackOpen() {
    if (mode !== "daily" || opened.current) return;
    opened.current = true;
    sendReaction(item.id, "opened").catch(() => { opened.current = false; });
  }

  function trackClick() {
    if (mode !== "daily") return;
    trackOpen();
    sendReaction(item.id, "clicked").catch(() => {});
  }

  return <article className="opportunity" data-opportunity={item.id}>
    <div className="opportunity-content">
      <div className="card-tags">
        <span className="card-type">{type}</span>
        {course && <span>{course}</span>}
        {item.job_levels?.map(level => <span key={level}>{jobLevels[level]}</span>)}
      </div>
      <h2>{item.title}</h2>
      {item.summary && <p className="description">{item.summary}</p>}
      {mode === "catalog" && Boolean(item.topics?.length) && <div className="card-tags">
        {item.topics?.map(topic => <span key={topic}>{topics[topic] || topic}</span>)}
      </div>}
      {(interests.length > 0 || preferred) && <div className="why">
        <h3>Почему тебе подходит</h3>
        <p>{interests.length > 0 && <>Совпадает с твоими интересами <strong>{interests.join(", ")}</strong>.</>}
          {preferred && <>{interests.length > 0 && " "}Этот тип есть в твоих предпочтениях.</>}</p>
      </div>}
      <div className="card-facts">
        <div className="practical">
          {place && <span>{place}</span>}
          {item.deadline ? <time dateTime={item.deadline}>{deadlineLabel(item.deadline)}</time>
            : !item.event_end && <span>Срок подачи не указан</span>}
          {item.event_end && <time dateTime={item.event_end}>
            {new Intl.DateTimeFormat("ru-RU", { dateStyle: "long", timeZone: "Europe/Moscow" }).format(new Date(item.event_end))}
          </time>}
        </div>
        {shortConditions && <p className="card-condition">{shortConditions}</p>}
        {hasDetails && <details onToggle={event => { if (event.currentTarget.open) trackOpen(); }}>
          <summary>Условия участия</summary>
          {detailedConditions && <p>{detailedConditions}</p>}
          {item.faculties.length > 0 && <p>Факультеты: {item.faculties.join(", ")}</p>}
          {item.programs.length > 0 && <p>Направления: {item.programs.join(", ")}</p>}
          {item.contact && <p>{item.contact}</p>}
        </details>}
      </div>
      <div className="card-links">
        {url && <a className="button card-cta wide" href={url} target="_blank" rel="noopener noreferrer" onClick={trackClick}>
          {primaryUrl ? "Перейти к участию" : "Открыть объявление"} <span aria-hidden="true">↗</span>
        </a>}
        {original && primaryUrl !== undefined && original !== primaryUrl && <a className="secondary-link"
          href={original} target="_blank" rel="noopener noreferrer" onClick={trackClick}>Первоисточник ↗</a>}
      </div>
      {mode === "daily" && <CardFeedback item={item} />}
    </div>
  </article>;
}
