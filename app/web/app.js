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
  universities = [],
  legacyInterestIds = [],
  view = "personalized",
  profileReturnView = "all",
  offset = 0,
  requestId = 0;
const form = $("profileForm").elements;
let staffSources = [], lastSync = {}, pendingBatch = [], staffSession = 0, statusRequest = 0;
let pollTimer;
function screen(name) {
  for (const id of ["auth", "profile", "feed", "staff"]) $(id).hidden = id !== name;
  $("nav").hidden = name === "auth";
  $("edit").hidden = name !== "feed";
}
function logout() {
  requestId++;
  staffSession++;
  clearTimeout(pollTimer);
  sessionStorage.removeItem("token");
  setRegistration(false);
  $("authForm").reset();
  screen("auth");
}
function errorText(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
}
async function api(path, method = "GET", body) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (sessionStorage.token)
    headers.Authorization = "Bearer " + sessionStorage.token;
  const response = await fetch("/api/v1" + path, {
    method,
    headers,
    body: body && JSON.stringify(body),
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
function fillGroups(selected) {
  const university = universities.find((item) => item.id === Number(form.university.value));
  const groups = (university?.faculties || []).flatMap((faculty) =>
    faculty.programs.flatMap((program) => program.groups.map((group) => ({
      id: group.id, name: group.name, context: faculty.name + ", " + program.name,
    }))),
  );
  const names = new Map();
  for (const group of groups) names.set(group.name, (names.get(group.name) || 0) + 1);
  groups.sort((first, second) => first.name.localeCompare(second.name, "ru") || first.id - second.id);
  form.group.replaceChildren(
    new Option("Выберите группу", ""),
    ...groups.map((group) => new Option(
      names.get(group.name) > 1 ? group.name + " (" + group.context + ")" : group.name,
      group.id,
    )),
  );
  form.group.disabled = !groups.length;
  $("saveProfile").disabled = !groups.length;
  $("groupHelp").textContent = groups.length ? "Группы из демонстрационного справочника ДГТУ." :
    (university ? "У этого университета пока нет доступных групп." : "Выберите университет, чтобы увидеть группы.");
  if (selected && groups.some((group) => group.id === selected)) form.group.value = selected;
}
async function profile(user, returnView = "all") {
  const id = ++requestId;
  profileReturnView = returnView;
  form.university.replaceChildren();
  form.group.replaceChildren();
  form.university.disabled = form.group.disabled = $("saveProfile").disabled = true;
  $("groupHelp").textContent = "Загружаем университет и группы…";
  screen("profile");
  try {
    const [tags, choices] = await Promise.all([api("/tags"), api("/universities?code=DSTU")]);
    if (id !== requestId) return;
    universities = choices;
    const p = user.profile;
    form.university.replaceChildren(
      new Option("Выберите университет", ""),
      ...universities.map((item) => new Option(item.name, item.id)),
    );
    const currentUniversity = universities.find((item) => item.name === p.university ||
      item.faculties.some((faculty) => faculty.programs.some((program) =>
        program.groups.some((group) => group.id === p.study_group_id))));
    const university = currentUniversity || (universities.length === 1 ? universities[0] : null);
    form.university.disabled = !universities.length;
    if (university) form.university.value = university.id;
    fillGroups(p.study_group_id);
    if (!universities.length) $("groupHelp").textContent = "В справочнике пока нет доступных университетов.";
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
  } catch (err) {
    if (id !== requestId) return;
    $("groupHelp").textContent = "Не удалось загрузить справочник. Вернитесь к возможностям и откройте профиль снова.";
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
function card(c) {
  const article = document.createElement("article");
  article.append(
    text(
      "div",
      [types[c.type], formats[c.format], c.city].filter(Boolean).join(" · "),
      "meta",
    ),
    text("h2", c.title),
    text("p", c.summary),
  );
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
  if (user.profile.profile_complete)
    await feed("personalized");
  else await profile(user);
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
    university_id: Number(form.university.value),
    study_group_id: Number(form.group.value),
    course: Number(form.course.value),
    interest_ids: [...interests, ...legacyInterestIds],
    preferred_types: chosen("types"),
  });
  if (id === requestId) await feed("personalized");
});
form.university.addEventListener("change", () => fillGroups());
on("edit", "click", async () => {
  const user = await api("/profile/me");
  if (sessionStorage.token) await profile(user, view);
});
on("exitProfile", "click", () => feed(profileReturnView));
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
if (sessionStorage.token) enter().catch((err) => errorText(err.message));
