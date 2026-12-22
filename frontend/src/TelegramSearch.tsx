import { useEffect, useState } from "react";
import { api } from "./api";

type Result = { username: string; title: string; kind: string };

export function TelegramSearch({ selected, full, disabled, follow }: {
  selected: string[]; full: boolean; disabled: boolean; follow: (name: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Result[]>([]);
  const [hint, setHint] = useState("");
  const [kind, setKind] = useState("");
  const q = query.trim();
  useEffect(() => {
    setResults([]);
    setHint("");
    if (q.length < 3) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setHint("Ищем в Telegram…");
      try {
        const found = await api<Result[]>("/student/telegram/search?q=" + encodeURIComponent(q),
          { signal: controller.signal });
        if (!controller.signal.aborted) {
          setResults(found);
          setHint(found.length ? "" : "Ничего не найдено. Проверь публичную ссылку или @username.");
        }
      } catch {
        if (!controller.signal.aborted) setHint("Поиск недоступен. Добавь источник по ссылке или @username ниже.");
      }
    }, 650);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [q]);

  const visible = results.filter(item => !kind || item.kind === kind);
  return <section className="tg-search" aria-label="Поиск источников">
    <strong>Telegram</strong>
    <div className="tg-query">
      <input type="search" value={query} aria-label="Поиск в Telegram" placeholder="Название, @username или t.me/…"
        maxLength={100} disabled={disabled} onChange={event => setQuery(event.target.value)}
        onKeyDown={event => { if (event.key === "Enter") event.preventDefault(); }} />
      <select aria-label="Тип источника" value={kind} onChange={event => setKind(event.target.value)}>
        <option value="">Все</option><option value="Канал">Каналы</option><option value="Группа">Группы</option>
      </select>
    </div>
    <small role="status">{hint || (results.length && !visible.length ? "Попробуй другой тип источника." :
      full ? "Выбрано три источника. Удали один, чтобы добавить новый." :
      results.length ? "Результаты поиска" : "Введи минимум три символа для поиска публичных каналов и групп.")}</small>
    {visible.map(item => {
      const added = selected.includes(item.username);
      return <div key={item.username} className="tg-result">
        <span aria-hidden="true">{Array.from(item.title)[0]}</span>
        <div><strong>{item.title}</strong><small>{item.kind} · @{item.username}</small></div>
        <button type="button" disabled={disabled || added || full} onClick={() => follow(item.username)}>
          {added ? "✓ Добавлен" : "Добавить"}
        </button>
      </div>;
    })}
  </section>;
}
