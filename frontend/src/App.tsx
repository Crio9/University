import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, message, sessionExpired, tokenKey } from "./api";
import type { Account } from "./api";
import { Staff } from "./Staff";
import { Student } from "./Student";

import { Header } from "./Header";

function Auth({ onLogin }: { onLogin: (token: string) => void }) {
  const [registering, setRegistering] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const credentials = { email: fields.get("email"), password: fields.get("password") };
    setBusy(true);
    setError("");
    try {
      if (registering) {
        await api("/auth/register", {
          method: "POST", body: { ...credentials, full_name: fields.get("full_name"), role: "student" },
        });
      }
      const result = await api<{ access_token: string }>("/auth/login", { method: "POST", body: credentials });
      onLogin(result.access_token);
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy(false);
    }
  }

  return <>
    <Header />
    <main className="container setup-grid auth-grid">
      <aside className="setup-aside">
        <p className="eyebrow">Для студентов ДГТУ</p>
        <h1>Возможности для старта в IT</h1>
        <p className="muted">Стажировки, встречи и хакатоны из твоих источников. До трёх предложений по твоим интересам.</p>
      </aside>
      <section className="auth-panel">
        <h2>{registering ? "Создать аккаунт" : "Войти"}</h2>
        <form className="stack" onSubmit={submit}>
          {registering && <label>Имя<input name="full_name" autoComplete="name" required maxLength={120} /></label>}
          <label>Электронная почта<input type="email" name="email" autoComplete="username" required /></label>
          <label>Пароль<input type="password" name="password" required minLength={registering ? 8 : 1}
            autoComplete={registering ? "new-password" : "current-password"} /></label>
          {error && <p className="alert" role="alert">{error}</p>}
          <button type="submit" className="button primary wide" disabled={busy}>
            {busy ? "Подождите…" : registering ? "Зарегистрироваться" : "Войти"} <span aria-hidden="true">→</span>
          </button>
          <button type="button" className="text-button" disabled={busy} onClick={() => {
            setRegistering(!registering);
            setError("");
          }}>{registering ? "Уже есть аккаунт" : "Создать аккаунт"}</button>
        </form>
      </section>
    </main>
  </>;
}

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(tokenKey));
  const [account, setAccount] = useState<Account | null>(null);
  const [error, setError] = useState("");

  function changeSession(next: string | null) {
    if (next) sessionStorage.setItem(tokenKey, next);
    else sessionStorage.removeItem(tokenKey);
    setAccount(null);
    setError("");
    setToken(next);
  }

  useEffect(() => {
    const expire = () => changeSession(null);
    window.addEventListener(sessionExpired, expire);
    return () => window.removeEventListener(sessionExpired, expire);
  }, []);

  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();
    api<Account>("/profile/me", { signal: controller.signal }).then(setAccount).catch(problem => {
      if (!controller.signal.aborted) setError(message(problem));
    });
    return () => controller.abort();
  }, [token]);

  const logout = () => changeSession(null);
  if (!token) return <Auth onLogin={changeSession} />;
  if (!account || account.role === "teacher") return <>
    <Header><button className="button" onClick={logout}>Выйти</button></Header>
    <main className="container page-space">
      {account?.role === "teacher"
        ? <p className="alert" role="alert">Войди под аккаунтом студента или сотрудника.</p>
        : <p role={error ? "alert" : "status"}>{error || "Загружаем профиль…"}</p>}
    </main>
  </>;
  return account.role === "student"
    ? <Student initialProfile={account.profile} onLogout={logout} />
    : <Staff onLogout={logout} />;
}
