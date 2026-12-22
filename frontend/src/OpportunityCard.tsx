import { jobLevels, safeUrl, topics, types } from "./api";
import type { Opportunity } from "./api";

const formats = { online: "Онлайн", onsite: "Очно", hybrid: "Гибрид", unknown: "" };

function deadlineLabel(value: string) {
  const endOfDay = value.endsWith("23:59:59+03:00");
  return "До " + new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "long",
    timeZone: "Europe/Moscow",
    timeStyle: endOfDay ? undefined : "short",
  }).format(new Date(value)) + (endOfDay ? "" : " МСК");
}

export function OpportunityCard({ item }: { item: Opportunity }) {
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

  return <article className="opportunity" data-opportunity={item.id} data-kind={item.type}>
    <div className="opportunity-content">
      <div className="card-tags">
        <span className="card-type">{type}</span>
        {course && <span>{course}</span>}
        {item.job_levels?.map(level => <span key={level}>{jobLevels[level]}</span>)}
      </div>
      <h2>{item.title}</h2>
      {item.summary && <p className="description">{item.summary}</p>}
      {(interests.length > 0 || preferred) && <div className="why">
        <h3>Почему тебе подходит</h3>
        <p>{interests.length > 0 && <>Твои темы — <strong>{interests.join(", ")}</strong>.</>}
          {preferred && <>{interests.length > 0 && " "}Ты выбрал этот формат возможности.</>}</p>
        {item.match_reasons.filter(reason => reason.startsWith("В программе") || reason.startsWith("Условия")).map(reason => <p key={reason}>{reason}.</p>)}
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
        {hasDetails && <details>
          <summary>Условия участия</summary>
          {detailedConditions && <p>{detailedConditions}</p>}
          {item.faculties.length > 0 && <p>Факультеты: {item.faculties.join(", ")}</p>}
          {item.programs.length > 0 && <p>Направления: {item.programs.join(", ")}</p>}
          {item.contact && <p>{item.contact}</p>}
        </details>}
      </div>
      <div className="card-links">
        {url && <a className="button card-cta wide" href={url} target="_blank" rel="noopener noreferrer">
          {primaryUrl ? "Перейти к участию" : "Открыть объявление"} <span aria-hidden="true">↗</span>
        </a>}
        {original && primaryUrl !== undefined && original !== primaryUrl && <a className="secondary-link"
          href={original} target="_blank" rel="noopener noreferrer">Первоисточник ↗</a>}
      </div>
    </div>
  </article>;
}
