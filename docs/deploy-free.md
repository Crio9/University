# Бесплатный HTTPS-стенд MyUni

Render Free запускает Docker-образ с фронтендом и FastAPI и выдаёт адрес `https://<имя>.onrender.com`. Neon Free хранит PostgreSQL отдельно от контейнера. GitHub Actions запускает синхронизацию каждые шесть часов и пишет в ту же базу, пока веб-сервис может спать. Для классификации используется размещённый у NVIDIA API с ключом и доступной квотой. Домен и GPU покупать не нужно. [Render Free](https://render.com/docs/free), [Neon Free](https://neon.com/docs/introduction/plans), [тарификация GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions), [ключ NVIDIA](https://docs.nvidia.com/nemo/retriever/latest/extraction/ngc-api-key/).

Render засыпает после 15 минут без входящих запросов и обычно просыпается примерно минуту. Откройте стенд перед защитой и дождитесь ответа `/ready`. У Neon Free 100 CU-часов и 1 ГБ хранения на проект. Render опрашивает `/health` без обращения к базе, чтобы проверки не мешали Neon засыпать. Пределы и доступ к панели провайдеров проверяйте в своих аккаунтах. [Ограничения Render](https://render.com/docs/free), [лимиты Neon](https://neon.com/docs/introduction/plans).

## 1. PostgreSQL в Neon

1. В [Neon Console](https://console.neon.tech/) создайте проект на Free, желательно PostgreSQL 16 и регион Frankfurt, если доступен.
2. В **Connect** выберите базу проекта и отключите **Connection pooling**. Скопируйте прямую строку подключения. Сохраните имя пользователя, закодированный пароль, хост и имя базы из копии строки. Уберите параметры исходной строки и соберите две версии из таблицы.

| Переменная | Строка подключения |
| --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://USER:PASSWORD@HOST/DB?ssl=verify-full` |
| `ALEMBIC_DATABASE_URL` | `postgresql+psycopg2://USER:PASSWORD@HOST/DB?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt` |

Обе строки относятся к одной и той же базе. Хост прямого подключения обычно без `-pooler`. На Render, в GitHub Actions и в локальном Docker системный набор CA лежит по пути `/etc/ssl/certs/ca-certificates.crt`. Вводите строки в панели секретов. [Подключение к Neon](https://neon.com/docs/connect/connect-from-any-app), [проверка сертификата Neon](https://neon.com/blog/avoid-mitm-attacks-with-psql-postgres-16).

Новый проект создаст чистый публичный каталог из стартовых карточек. Для переноса существующих студентов и редакторских правок нужен отдельный перенос из нужного PostgreSQL до первого деплоя. Используйте `pg_dump` и `pg_restore` в пустую базу, предварительно проверив, какие данные разрешено переносить. [Импорт PostgreSQL в Neon](https://neon.com/docs/import/migrate-from-postgres).

## 2. Сервис в Render

1. В [Render Dashboard](https://dashboard.render.com/) выберите **New → Blueprint**, подключите GitHub и выберите `Crio9/University`. Укажите ветку `feature/myuni-defense-scenarios` и файл `render.yaml`.
2. Убедитесь, что Blueprint создаёт один **Free Web Service**. Введите `DATABASE_URL` и `ALEMBIC_DATABASE_URL`. `JWT_SECRET` для Blueprint сгенерирует Render.
3. Нажмите **Deploy Blueprint** и дождитесь **Live**. При старте Docker выполняет Alembic и подготавливает стартовый каталог. Для классификации по кнопке Staff добавьте `NVIDIA_API_KEY` из [NVIDIA API Catalog](https://build.nvidia.com/) в **Environment** созданного сервиса. Подставьте выданный Render HTTPS-адрес:

```bash
curl -fsS https://myuni-student-demo.onrender.com/ready
```

Ожидаемый ответ — `{"status":"ready"}`. Если нужен ручной вариант, создайте **New → Web Service**, выберите тот же репозиторий, ветку и **Docker / Free**. Укажите Docker Command `sh scripts/start-hosted.sh`, Health Check Path `/health` и переменные из [render.yaml](../render.yaml). Для `JWT_SECRET` используйте случайное значение из `openssl rand -hex 32`. [Render Blueprints](https://render.com/docs/infrastructure-as-code), [Render Docker](https://render.com/docs/docker).

## 3. Автоматический импорт

GitHub исполняет запланированный workflow из ветки по умолчанию. У `Crio9/University` это `develop`. Чтобы подключить расписание без изменения `develop`, создайте в своём GitHub отдельный **публичный** репозиторий, например `myuni-catalog-sync`, с веткой `main`. Скопируйте туда один файл [catalog-sync.yml](../.github/workflows/catalog-sync.yml) по пути `.github/workflows/catalog-sync.yml`. Этот workflow сам скачивает код из ветки стенда. Если команда согласует добавление файла в `develop`, тот же workflow можно запустить из основного репозитория.

1. В репозитории, где лежит workflow, откройте **Settings → Secrets and variables → Actions**. Добавьте `MYUNI_DATABASE_URL` со значением `DATABASE_URL` из Neon и `MYUNI_NVIDIA_API_KEY` с ключом NVIDIA. Если используете другой доступный NIM, задайте одно и то же имя модели в переменной Actions `MYUNI_NVIDIA_MODEL` и в переменной Render `NVIDIA_MODEL`.
2. После успешной проверки `/ready` откройте **Actions → MyUni catalog sync → Run workflow**. Запуск импортирует до десяти записей из каждого источника и обрабатывает также до 20 ранее ожидавших записей. В логе по каждому источнику появятся статусы, количества и ID. `empty` у Timepad допустим, если подходящих будущих событий в Ростове нет. Ошибка источника или классификации помечает запуск неуспешным. Результаты исправных источников сохраняются в PostgreSQL.
3. Проверьте первый запуск по расписанию. Расписание настроено на 00:17, 06:17, 12:17 и 18:17 UTC. Возможна задержка. GitHub отключает расписания в публичных репозиториях после 60 дней без активности. Их можно снова включить в Actions. [Правила расписаний GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

Активные источники — Telegram `dstu_live`, Telegram `rndtechevents` и Timepad. Для сайтов организаторов используется редакционный импорт. VK и hh пока не входят в автоматическое расписание. Без ключа NVIDIA исходники накапливаются в очереди, стартовый каталог остаётся доступен. С ключом неоднозначные объявления остаются на проверке Staff. Если NVIDIA возвращает ошибку, проверьте доступ к модели и квоту в кабинете NVIDIA. [Текущие источники](../app/services/catalog_sources.py), [ограничения размещённого API NVIDIA](https://docs.nvidia.com/aiq-blueprint/2.2.0-rc1/customization/swapping-models.html#nvidia-hosted-api-considerations).

## 4. Staff и проверка перед защитой

Зарегистрируйте свой аккаунт на публичной странице. Для назначения роли можно использовать Docker на своём компьютере. Вставьте прикладную строку Neon по скрытому приглашению и укажите почту только что созданного аккаунта.

```bash
git clone --branch feature/myuni-defense-scenarios https://github.com/Crio9/University.git
cd University
docker build -t myuni-operator .
read -rsp 'DATABASE_URL: ' DATABASE_URL
printf '\n'
export DATABASE_URL
docker run --rm -e DATABASE_URL -e DEBUG=false \
  -e PGSSLROOTCERT=/etc/ssl/certs/ca-certificates.crt \
  myuni-operator python -m scripts.manage_roles grant --email staff@example.org --role staff
unset DATABASE_URL
```

- Под сотрудником откройте «Загрузить новые возможности» и отчёт по источникам. Найдите один ID из отчёта в списке публикаций. Обновите ленту под отдельным студентом и проверьте заголовок карточки, условия и ссылку на источник.
- С телефона или из другой сети откройте тот же адрес и зарегистрируйте студента. Проверьте анкету, три набора интересов, «Для меня», «Все возможности» и ссылку первоисточника. Со студенческим токеном запрос `POST /api/v1/ingest/sources/sync` должен вернуть `403`.
- Сделайте повторный deploy и повторный sync. Убедитесь, что аккаунты сохранились и повторные сообщения учитываются как дубликаты.

Если сервис в Render не становится **Live**, смотрите логи миграций, обе строки подключения и статус Neon. Если `/health` отвечает, а `/ready` — нет, проверьте подключение к базе, её квоту и применённую версию схемы. Если один из источников недоступен из GitHub Actions, его имя и причина будут в логе. Для разовой доставки материалов можно использовать JSON-импорт Telegram или редакционный импорт Staff.

Свою PostgreSQL можно периодически сохранять в закрытый файл через `pg_dump` с прямым подключением Neon. Для своего Linux-сервера с Docker и собственным HTTPS-прокси есть [отдельная инструкция](student-demo.md#публикация-по-https).
