"use strict";
const $ = (id) => document.getElementById(id);
const topics = {
  BACKEND: "Backend",
  FRONTEND: "Frontend",
  AI_DATA: "AI и данные",
  SECURITY: "Кибербезопасность",
  DEVOPS: "DevOps",
  RESEARCH: "Исследования",
};
const types = {
  internship: "Стажировка",
  junior_job: "Junior-вакансия",
  hackathon: "Хакатон",
  grant: "Грант",
  event: "Семинар / мероприятие",
  learning: "Обучение",
};
const formats = {
  online: "Онлайн",
  onsite: "Очно",
  hybrid: "Гибридный формат",
  unknown: "Формат уточняется",
};
let registering = false,
  legacyInterestIds = [],
  view = "personalized",
  offset = 0,
  requestId = 0;
const form = $("profileForm").elements;
let staffSources = [], lastSync = {}, pendingBatch = [], staffSession = 0, statusRequest = 0;
let pollTimer, dailyTimer;
let dailyState = null;
function screen(name) {
  for (const id of ["auth", "sources", "profile", "daily", "feed", "staff"]) $(id).hidden = id !== name;
  $("nav").hidden = name === "auth";
  $("edit").hidden = !["daily", "feed"].includes(name);
  $("editSources").hidden = !["daily", "feed"].includes(name);
}
function logout() {
  requestId++;
  staffSession++;
  clearTimeout(pollTimer);
  clearTimeout(dailyTimer);
  dailyState = null;
  sessionStorage.removeItem("token");
  setRegistration(false);
  $("authForm").reset();
  screen("auth");
}
function errorText(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}
async function api(path, method = "GET", body, keepalive = false) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (sessionStorage.token)
    headers.Authorization = "Bearer " + sessionStorage.token;
  const response = await fetch("/api/v1" + path, {
    method,
    headers,
    body: body && JSON.stringify(body),
    keepalive,
  });
  if (response.status === 429)
    throw Error("Слишком много запросов. Попробуйте снова через минуту.");
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth")) logout();
    const detail =
      typeof data.detail === "string"
        ? data.detail
        : "Проверьте введённые данные";
    throw Error(
      {
        401: "Войдите снова или проверьте почту и пароль",
        409: "Эта почта уже зарегистрирована",
      }[response.status] || detail,
    );
  }
  return data;
}
function on(id, event, handler) {
  $(id).addEventListener(event, async (e) => {
    e.preventDefault();
    const button =
      e.submitter ||
      (e.currentTarget.tagName === "BUTTON" ? e.currentTarget : null);
    if (button?.disabled) return;
    if (button) button.disabled = true;
    errorText("");
    try {
      await handler(e);
    } catch (err) {
      errorText(err.message);
    } finally {
      if (button) button.disabled = false;
    }
  });
}
function text(tag, value, css) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (css) node.className = css;
  return node;
}
function checks(id, entries, selected) {
  $(id).replaceChildren(
    ...entries.map(([value, title]) => {
      const label = document.createElement("label"),
        input = document.createElement("input");
      input.type = "checkbox";
      input.value = value;
      input.checked = selected.includes(value);
      label.append(input, title);
      return label;
    }),
  );
}
async function profile(user, duringCollection = false) {
  const id = ++requestId;
  clearTimeout(dailyTimer);
  $("profileProgress").hidden = !duringCollection;
  $("profileProgress").textContent = "Пока ты заполняешь профиль, сервис собирает публикации.";
  $("exitProfile").hidden = !user.profile.profile_complete;
  $("saveProfile").disabled = true;
  $("topics").replaceChildren();
  screen("profile");
  try {
    const tags = await api("/tags");
    if (id !== requestId) return;
    const p = user.profile;
    const entries = Object.entries(topics).flatMap(([code, label]) =>
      tags.filter((tag) => tag.code === code).map((tag) => [tag.id, label]),
    );
    legacyInterestIds = (p.interest_ids || []).filter(
      (id) => !entries.some(([visibleId]) => visibleId === id),
    );
    form.course.value = p.course || "";
    checks(
      "topics",
      entries,
      p.interest_ids || [],
    );
    checks("types", Object.entries(types), p.preferred_types || []);
    $("saveProfile").disabled = false;
  } catch (err) {
    if (id !== requestId) return;
    throw err;
  }
}
function link(label, url) {
  if (!url) return null;
  try {
    const u = new URL(url);
    if (!["https:", "http:"].includes(u.protocol)) return null;
    const a = text("a", label);
    a.href = u.href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  } catch {
    return null;
  }
}
function card(c, daily = false) {
  const article = document.createElement("article");
  article.append(
    text(
      "div",
      [types[c.type], daily && c.format === "unknown" ? null : formats[c.format], c.city]
        .filter(Boolean).join(" · "),
      "meta",
    ),
    text("h2", c.title),
  );
  if (c.summary) article.append(text("p", c.summary));
  if (c.deadline)
    article.append(
      text(
        "p",
        "Приём заявок до " +
          new Intl.DateTimeFormat("ru-RU", {
            dateStyle: "long",
            timeZone: "Europe/Moscow",
            ...(c.deadline.endsWith("23:59:59+03:00") ? {} : { timeStyle: "short" }),
          }).format(new Date(c.deadline)) +
          (c.deadline.endsWith("23:59:59+03:00") ? "" : " МСК"),
        "meta",
      ),
    );
  if (daily && !c.deadline) article.append(text("p", "Срок не найден · проверь в объявлении", "meta"));
  if (c.match_reasons.length)
    article.append(
      text(
        "p",
        c.match_reasons
          .map((r) =>
            r.replace(
              /По интересу (\w+)/,
              (_, t) => "По интересу «" + (topics[t] || t) + "»",
            ),
          )
          .join(" · "),
        "reason",
      ),
    );
  if (daily) {
    appendDailyActions(article, c);
    return article;
  }
  if (c.conditions) article.append(text("p", c.conditions));
  if (c.courses.length) article.append(text("p", "Курсы: " + c.courses.join(", ")));
  if (c.faculties.length) article.append(text("p", "Факультеты: " + c.faculties.join(", ")));
  if (c.programs.length) article.append(text("p", "Направления: " + c.programs.join(", ")));
  if (c.contact) article.append(text("p", c.contact));
  const source = link("Открыть источник ↗", c.source_url);
  if (source) article.append(source);
  if (c.action_url && c.action_url !== c.source_url) {
    const action = link("Перейти к участию ↗", c.action_url);
    if (action) article.append(" · ", action);
  }
  return article;
}
async function feed(next = view, append = false) {
  clearTimeout(dailyTimer);
  const id = ++requestId,
    start = append ? offset : 0;
  const data = await api(
    "/opportunities?view=" + next + "&limit=20&offset=" + start,
  );
  if (id !== requestId) return;
  view = next;
  offset = start + data.items.length;
  if (!append) $("cards").replaceChildren();
  $("cards").append(...data.items.map(card));
  $("count").textContent = offset
    ? "Показано: " + offset
    : "Пока нет актуальных предложений. Попробуйте общий каталог или измените интересы.";
  $("more").hidden = data.items.length < 20;
  for (const mode of ["all", "personalized"])
    $(mode).setAttribute("aria-pressed", String(view === mode));
  screen("feed");
}
const sourceNames = { dstu_live: "ДГТУ · Telegram", rndtechevents: "RndTech.Events · Telegram", timepad: "Timepad" };
const reviewReasons = {
  classification_failed: "Ошибка классификации",
  editorial_review_required: "Нужна редакторская проверка",
  not_an_open_opportunity: "В исходнике нет открытого предложения",
  location_unconfirmed: "Место или онлайн-формат не подтверждены",
  expired: "Срок истёк",
  registration_unavailable_or_ambiguous: "Регистрация закрыта или её статус неоднозначен",
  open_registration_unconfirmed: "Открытая регистрация не подтверждена",
  deadline_missing: "Не указан срок подачи заявки",
  deadline_unconfirmed: "Срок подачи заявки не подтверждён",
  event_dates_need_review: "Нужно сверить даты мероприятия",
  audience_needs_review: "Нужно сверить условия участия",
  action_link_unconfirmed: "Не подтверждена ссылка на участие",
  publication_requirements_unmet: "Нужно проверить условия публикации",
};

function renderSources() {
  $("sourceReport").replaceChildren(...staffSources.map((source) => {
    const name = sourceNames[source.id] || source.id;
    const result = lastSync[source.id];
    if (!result) return text("li", name + " — ожидает загрузки");
    if (result.status === "error") {
      const reason = result.reason === "timeout" ? "источник не ответил вовремя" : result.reason;
      return text("li", name + " — ошибка источника: " + reason);
    }
    if (result.status === "empty") return text("li", name + " — подходящих исходников нет");
    return text("li", name + " — получено исходников: " + result.received +
      ", добавлено: " + result.inserted + ", повторов: " + result.duplicates +
      ", обновлено среди повторов: " + result.updated);
  }));
}

function renderPublication(item) {
  const row = text("li", "");
  const states = { published: "Скрыта из каталога", archived: "В архиве", rejected: "Отклонена" };
  const waiting = item.publication_reasons.includes("awaiting_classification");
  const label = item.active ? "Опубликовано" : waiting ? "Ожидает обработки" :
    states[item.publication_status] || "Требует проверки";
  row.append(text("strong", label), " · #" + item.id + " · ");
  row.append(link(item.title, item.source_url) || text("span", item.title));
  const reasons = item.publication_reasons.map((reason) => reviewReasons[reason]).filter(Boolean);
  if (reasons.length) row.append(text("div", reasons.join(" · "), "meta"));
  return row;
}

async function refreshStaffStatus(session, remaining = 45) {
  clearTimeout(pollTimer);
  const generation = ++statusRequest;
  const ids = new Set([...Object.values(lastSync).flatMap((item) => item.raw_ids || []), ...pendingBatch]);
  const query = new URLSearchParams();
  for (const id of ids) query.append("raw_id", id);
  const status = await api("/staff/opportunities/status?" + query);
  if (session !== staffSession || generation !== statusRequest) return;
  $("processPending").hidden = !status.classifier_enabled || status.pending === 0;
  $("classifierStatus").textContent = "В очереди: " + status.pending + ". " +
    (status.classifier_enabled
      ? "После классификации опубликованные карточки появятся в каталоге."
      : "NVIDIA не настроен. Добавьте ключ в файл настроек стенда и повторите запуск. Затем обновите статусы и нажмите «Обработать ожидающие».");
  $("publicationReport").replaceChildren(...status.items.map(renderPublication));
  const waiting = status.items.some((item) => item.publication_reasons.includes("awaiting_classification"));
  if (waiting && status.classifier_enabled && remaining) {
    pollTimer = setTimeout(() => {
      refreshStaffStatus(session, remaining - 1).catch((err) => {
        if (session === staffSession) errorText(err.message);
      });
    }, 2000);
  }
}

async function enterStaff() {
  const session = ++staffSession;
  const sources = await api("/ingest/sources");
  if (session !== staffSession) return;
  staffSources = sources.filter((source) => source.state === "active");
  lastSync = {};
  pendingBatch = [];
  $("syncMessage").textContent = "";
  renderSources();
  await refreshStaffStatus(session);
  if (session === staffSession) screen("staff");
}

async function enter() {
  const user = await api("/profile/me");
  if (["staff", "admin"].includes(user.role)) {
    await enterStaff();
    return;
  }
  if (user.role !== "student") {
    logout();
    throw Error("Для студенческой ленты войдите под аккаунтом студента.");
  }
  const id = ++requestId;
  await refreshDaily(id);
}
function setRegistration(enabled) {
  registering = enabled;
  $("nameLabel").hidden = !registering;
  $("authForm").elements.full_name.required = registering;
  $("authForm").elements.password.autocomplete = registering
    ? "new-password"
    : "current-password";
  $("authForm").elements.password.minLength = registering ? 8 : 1;
  $("authTitle").textContent = registering ? "Регистрация" : "Вход";
  $("submitAuth").textContent = registering ? "Зарегистрироваться" : "Войти";
  $("toggleAuth").textContent = registering
    ? "Уже есть аккаунт"
    : "Создать аккаунт";
}
on("toggleAuth", "click", () => setRegistration(!registering));
on("authForm", "submit", async (e) => {
  const { email, password, full_name } = Object.fromEntries(
    new FormData(e.target),
  );
  if (registering)
    await api("/auth/register", "POST", {
      email,
      password,
      full_name,
      role: "student",
    });
  const result = await api("/auth/login", "POST", { email, password });
  sessionStorage.setItem("token", result.access_token);
  e.target.reset();
  await enter();
});
on("profileForm", "submit", async () => {
  const id = requestId;
  const chosen = (id) =>
    Array.from($(id).querySelectorAll(":checked"), (c) => c.value);
  const interests = chosen("topics").map(Number);
  if (!interests.length) throw Error("Выберите хотя бы один интерес");
  await api("/profile/student", "PUT", {
    course: Number(form.course.value),
    interest_ids: [...interests, ...legacyInterestIds],
    preferred_types: chosen("types"),
  });
  if (id === requestId) await refreshDaily(++requestId);
});
on("edit", "click", async () => {
  const user = await api("/profile/me");
  if (sessionStorage.token) await profile(user);
});
on("exitProfile", "click", () => refreshDaily(++requestId));
on("logout", "click", logout);
on("all", "click", () => feed("all"));
on("personalized", "click", () => feed("personalized"));
on("more", "click", () => feed(view, true));
on("syncSources", "click", async () => {
  const session = staffSession;
  $("syncMessage").textContent = "Загружаем исходники…";
  try {
    const report = await api("/ingest/sources/sync", "POST", {});
    if (session !== staffSession) return;
    lastSync = report;
    renderSources();
    await refreshStaffStatus(session);
  } finally {
    if (session === staffSession) $("syncMessage").textContent = "";
  }
});
on("processPending", "click", async () => {
  const session = staffSession;
  const result = await api("/ingest/process-pending?include_ids=true", "POST");
  if (session !== staffSession) return;
  pendingBatch = result.raw_ids;
  await refreshStaffStatus(session);
});
on("refreshImport", "click", () => refreshStaffStatus(staffSession));


const platforms = { telegram: "Telegram", vk: "VK", website: "РКСИ · UMIRHack" };
const rksiUrl = "https://rksi.ru/umirhack2026";

function sourceRow(saved = { platform: "telegram", username: "" }) {
  const row = text("div", "", "source-row");
  const platform = document.createElement("select");
  platform.setAttribute("aria-label", "Площадка");
  for (const [value, label] of Object.entries(platforms)) {
    const option = text("option", label);
    option.value = value;
    platform.append(option);
  }
  platform.value = saved.platform;
  const username = document.createElement("input");
  username.setAttribute("aria-label", "Username или ссылка");
  username.placeholder = "@username или ссылка";
  username.value = saved.username;
  username.maxLength = 100;
  const remove = text("button", "×", "remove-source");
  remove.type = "button";
  remove.setAttribute("aria-label", "Удалить источник");
  remove.addEventListener("click", () => {
    row.remove();
    syncSourceButtons();
  });
  const syncWebsite = () => {
    username.readOnly = platform.value === "website";
    if (username.readOnly) username.value = rksiUrl;
    else if (username.value === rksiUrl) username.value = "";
  };
  platform.addEventListener("change", syncWebsite);
  syncWebsite();
  row.append(platform, username, remove);
  $("sourceRows").append(row);
  syncSourceButtons();
}

function syncSourceButtons() {
  const rows = [...$("sourceRows").children];
  $("addSource").hidden = rows.length >= 3;
  for (const row of rows) row.querySelector(".remove-source").hidden = rows.length === 1;
}

function showSources() {
  requestId++;
  clearTimeout(dailyTimer);
  $("sourceRows").replaceChildren();
  const sources = dailyState?.sources || [];
  (sources.length ? sources : [undefined]).forEach(sourceRow);
  $("tryDemo").hidden = !dailyState?.demo_available;
  screen("sources");
}

async function startCollection(body, id) {
  await api("/student/daily", "POST", body);
  if (id !== requestId) return;
  if (!dailyState?.profile_complete) {
    const user = await api("/profile/me");
    if (id === requestId) await profile(user, true);
    return;
  }
  await refreshDaily(id);
}

function savedCollection(data, retry = false) {
  return { demo: data.demo, sources: data.sources, retry };
}

async function refreshDaily(id, autoStart = true) {
  clearTimeout(dailyTimer);
  const data = await api("/student/daily");
  if (id !== requestId) return;
  dailyState = data;
  if (data.status === "new") {
    if (autoStart && (data.demo || data.sources.length)) {
      if (data.profile_complete) {
        data.status = "collecting";
        renderDaily(data);
      }
      await startCollection(savedCollection(data), id);
    } else {
      showSources();
    }
    return;
  }
  if (data.status === "profile_needed" || (!data.profile_complete && data.status === "collecting")) {
    const user = await api("/profile/me");
    if (id === requestId) await profile(user, data.status === "collecting");
    return;
  }
  renderDaily(data);
  if (data.status === "collecting") {
    dailyTimer = setTimeout(() => refreshDaily(id).catch((err) => {
      if (id === requestId) errorText(err.message);
    }), 1500);
  }
}

function renderDaily(data) {
  const [year, month, day] = data.day.split("-").map(Number);
  const date = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", timeZone: "UTC" })
    .format(new Date(Date.UTC(year, month - 1, day)));
  $("dailyDate").textContent = data.demo ? date + " · Учебная подборка" : date + " · Твоя подборка";
  const statuses = {
    collecting: "Читаем публикации и проверяем, что подходит под твои интересы…",
    interrupted: "Сбор прервался. Попробуй запустить его снова.",
    error: "Не удалось прочитать выбранные источники.",
    ready: data.items.length
      ? "Из твоих источников, по твоим интересам."
      : "Сегодня в этих источниках подходящих возможностей не нашлось.",
  };
  $("dailyStatus").textContent = statuses[data.status];
  $("dailyCards").replaceChildren(...data.items.map((item) => card(item, true)));
  const failures = data.report.filter((item) => item.status === "error");
  $("collectionReport").replaceChildren(...failures.map((item) =>
    text("li", platforms[item.source.platform] + " · " + item.source.username + " — " + item.reason),
  ));
  $("collectionReport").hidden = !failures.length;
  $("retryDaily").hidden = !(failures.length || data.status === "interrupted");
  $("openCatalog").hidden = data.status !== "ready";
  screen("daily");
}

function sendReaction(rawId, kind, reason) {
  return api("/student/daily/feedback", "POST", { raw_id: rawId, kind, reason }, true);
}

function appendDailyActions(article, item) {
  const action = link(item.action_url ? "Перейти к участию ↗" : "Открыть объявление ↗",
    item.action_url || item.source_url);
  const source = item.action_url && item.action_url !== item.source_url
    ? link("Первоисточник ↗", item.source_url) : null;
  const details = text("details", "", "opportunity-details");
  details.append(text("summary", "Условия и ссылки"));
  if (item.conditions) details.append(text("p", item.conditions));
  if (item.courses.length) details.append(text("p", "Курсы: " + item.courses.join(", ")));
  if (item.faculties.length) details.append(text("p", "Факультеты: " + item.faculties.join(", ")));
  if (item.programs.length) details.append(text("p", "Направления: " + item.programs.join(", ")));
  if (item.contact) details.append(text("p", item.contact));
  if (!item.conditions && !item.courses.length && !item.contact)
    details.append(text("p", "Подробные условия — в исходной публикации.", "meta"));
  let opened = false;
  function trackOpen() {
    if (opened) return;
    opened = true;
    sendReaction(item.id, "opened").catch(() => { opened = false; });
  }
  details.addEventListener("toggle", () => { if (details.open) trackOpen(); });
  const actions = text("div", "", "opportunity-actions");
  for (const node of [action, source]) {
    if (!node) continue;
    node.className = node === action ? "action-link" : "source-link";
    node.addEventListener("click", () => {
      trackOpen();
      sendReaction(item.id, "clicked").catch(() => {});
    });
    actions.append(node);
  }
  const feedback = text("div", "", "feedback");
  const dismiss = text("button", "Неинтересно");
  const applied = text("button", "Откликнулся");
  dismiss.type = applied.type = "button";
  const reasonForm = text("form", "", "feedback-reason");
  reasonForm.hidden = true;
  const reason = document.createElement("input");
  reason.maxLength = 300;
  reason.placeholder = "Причина (необязательно)";
  reason.setAttribute("aria-label", "Почему неинтересно");
  const save = text("button", "Сохранить");
  const close = text("button", "Отмена");
  close.type = "button";
  reasonForm.append(reason, save, close);
  const status = text("span", "", "meta");
  status.setAttribute("role", "status");
  function mark(kind) {
    dismiss.setAttribute("aria-pressed", String(kind === "dismissed"));
    applied.setAttribute("aria-pressed", String(kind === "applied"));
    status.textContent = kind === "dismissed" ? "Отмечено как неинтересное" :
      kind === "applied" ? "Отклик отмечен" : "";
  }
  mark(item.feedback);
  dismiss.addEventListener("click", () => {
    reasonForm.hidden = !reasonForm.hidden;
    if (!reasonForm.hidden) reason.focus();
  });
  close.addEventListener("click", () => { reasonForm.hidden = true; dismiss.focus(); });
  applied.addEventListener("click", async () => {
    applied.disabled = true;
    try {
      await sendReaction(item.id, "applied");
      mark("applied");
      reasonForm.hidden = true;
    } catch (err) {
      status.textContent = err.message;
    } finally {
      applied.disabled = false;
    }
  });
  reasonForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try {
      await sendReaction(item.id, "dismissed", reason.value.trim());
      mark("dismissed");
      reasonForm.hidden = true;
      dismiss.focus();
    } catch (err) {
      status.textContent = err.message;
    } finally {
      save.disabled = false;
    }
  });
  feedback.append(dismiss, applied, status, reasonForm);
  article.append(details, actions, feedback);
}

on("addSource", "click", () => sourceRow());
on("editSources", "click", showSources);
on("sourceForm", "submit", () => {
  const sources = [...$("sourceRows").children].map((row) => ({
    platform: row.querySelector("select").value,
    username: row.querySelector("input").value.trim(),
  })).filter((source) => source.username);
  if (!sources.length) throw Error("Добавь хотя бы один источник");
  return startCollection({ sources }, ++requestId);
});
on("tryDemo", "click", () => startCollection({ demo: true }, ++requestId));
on("retryDaily", "click", () => startCollection(savedCollection(dailyState, true), ++requestId));
on("openCatalog", "click", () => feed("all"));
on("backDaily", "click", () => refreshDaily(++requestId));
if (sessionStorage.token) enter().catch((err) => errorText(err.message));
