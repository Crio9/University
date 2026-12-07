import { useEffect, useState } from "react";
import { api, message, safeUrl } from "./api";
import { Header } from "./Header";

interface StaffSource {
  id: string;
  state: string;
  url: string;
}

type SyncRow = { status: "error" | "empty"; reason?: string } | {
  status: "ok"; received: number; inserted: number; duplicates: number; updated: number; raw_ids: number[];
};
type SyncReport = Record<string, SyncRow>;

interface Publication {
  id: number;
  title: string;
  source_url: string | null;
  publication_status: string;
  publication_reasons: string[];
  active: boolean;
}

interface Status {
  classifier_enabled: boolean;
  pending: number;
  items: Publication[];
}

const sourceNames: Record<string, string> = { dstu_live: "ДГТУ · Telegram", rndtechevents: "RndTech.Events · Telegram", timepad: "Timepad" };
const reviewReasons: Record<string, string> = {
  classification_failed: "Ошибка классификации",
  editorial_review_required: "Нужна редакторская проверка",
  not_an_open_opportunity: "В исходнике нет открытого предложения",
  location_unconfirmed: "Место или онлайн-формат не подтверждены",
  expired: "Срок истёк",
  registration_unavailable_or_ambiguous: "Статус регистрации неоднозначен",
  open_registration_unconfirmed: "Открытая регистрация не подтверждена",
  deadline_missing: "Не указан срок подачи заявки",
  deadline_unconfirmed: "Срок не подтверждён",
  event_dates_need_review: "Нужно сверить даты мероприятия",
  audience_needs_review: "Нужно сверить условия участия",
  action_link_unconfirmed: "Не подтверждена ссылка на участие",
  publication_requirements_unmet: "Нужно проверить условия публикации",
};

function syncLabel(row?: SyncRow) {
  if (!row) return "Ожидает загрузки";
  if (row.status !== "ok") return row.status === "empty" ? "Подходящих исходников нет"
    : "Ошибка источника" + (row.reason ? ` · ${row.reason}` : "");
  return `Получено ${row.received} · новых ${row.inserted} · повторов ${row.duplicates} · обновлено ${row.updated}`;
}

export function Staff({ onLogout }: { onLogout: () => void }) {
  const [sources, setSources] = useState<StaffSource[]>([]);
  const [report, setReport] = useState<SyncReport>({});
  const [batch, setBatch] = useState<number[]>([]);
  const [status, setStatus] = useState<Status>();
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api<StaffSource[]>("/ingest/sources", { signal: controller.signal })
      .then(items => { if (!controller.signal.aborted) setSources(items.filter(source => source.state === "active")); })
      .catch(problem => { if (!controller.signal.aborted) setError(message(problem)); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const ids = [...new Set([...Object.values(report).flatMap(row => row.status === "ok" ? row.raw_ids : []), ...batch])];
    const query = new URLSearchParams(ids.slice(0, 100).map(id => ["raw_id", String(id)]));
    let timer: number | undefined;
    async function refresh(turns: number) {
      try {
        const data = await api<Status>("/staff/opportunities/status?" + query, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setStatus(data);
        if (turns && data.classifier_enabled && data.items.some(item => item.publication_reasons.includes("awaiting_classification"))) {
          timer = window.setTimeout(() => void refresh(turns - 1), 2000);
        }
      } catch (problem) {
        if (!controller.signal.aborted) setError(message(problem));
      }
    }
    void refresh(45);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [report, batch, revision]);

  async function action(label: string, task: () => Promise<void>) {
    setBusy(label);
    setError("");
    try {
      await task();
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy("");
    }
  }

  return <>
    <Header><nav className="topnav" aria-label="Сотрудник"><button className="text-button" onClick={onLogout}>Выйти</button></nav></Header>
    <main className="container page-space staff">
      <h1>Импорт возможностей</h1>
      {error && <p className="alert" role="alert">{error}</p>}
      <div className="inline-buttons">
        <button className="button primary" disabled={!!busy} onClick={() => void action("Загружаем источники…", async () => {
          setReport(await api<SyncReport>("/ingest/sources/sync", { method: "POST", body: {} }));
        })}>Загрузить новые возможности</button>
        <button className="button" disabled={!!busy} onClick={() => { setError(""); setRevision(n => n + 1); }}>Обновить статусы</button>
      </div>
      {busy && <p role="status">{busy}</p>}
      <h2>Источники</h2>
      <ul className="staff-list">{sources.map(source => <li key={source.id}>
        <strong>{sourceNames[source.id] || source.id}</strong><span>{syncLabel(report[source.id])}</span>
      </li>)}</ul>
      <h2>Классификация и публикация</h2>
      {status && <p className="muted" role="status">В очереди: {status.pending}. {
        status.classifier_enabled ? "Классификатор NVIDIA настроен." : "Классификатор NVIDIA не настроен."
      }</p>}
      {status?.classifier_enabled && status.pending > 0 && <button className="button" disabled={!!busy}
        onClick={() => void action("Запускаем обработку…", async () => {
          const result = await api<{ raw_ids: number[] }>("/ingest/process-pending?include_ids=true", { method: "POST" });
          setBatch(result.raw_ids);
        })}>Обработать ожидающие</button>}
      <ul className="staff-list">{status?.items.map(item => {
        const url = safeUrl(item.source_url);
        const label = item.active ? "Опубликовано" : item.publication_reasons.includes("awaiting_classification") ? "Ожидает обработки" :
          ({ archived: "В архиве", rejected: "Отклонено", published: "Скрыто из каталога" }[item.publication_status] || "Требует проверки");
        return <li key={item.id}>
          <div><strong>{label}</strong> · #{item.id} · {url
            ? <a href={url} target="_blank" rel="noopener noreferrer">{item.title}</a> : item.title}</div>
          {item.publication_reasons.length > 0 && <span>{item.publication_reasons.map(reason => reviewReasons[reason] || reason).join(" · ")}</span>}
        </li>;
      })}</ul>
    </main>
  </>;
}
