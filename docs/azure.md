# MyUni в Azure App Service

Для пилота подходит один процесс Linux с Python 3.12 и отдельная PostgreSQL. У студенческих подписок могут отличаться доступные регионы и квоты. Перед созданием ресурсов проверь доступность региона, остаток кредита и ограничение расходов в [Azure for Students](https://azure.microsoft.com/en-us/free/students/). Оставь защиту расходов включённой. При исчерпании кредита сервисы могут остановиться.

## Подготовка приложения

Из корня репозитория после установки зависимостей фронтенда выполни `bash scripts/package-azure.sh`. Архив `.local/myuni-azure.zip` включает готовый фронтенд, Python-код, зависимости в requirements.txt, миграции и скрипты старта. Для публикации этой сборки достаточно ZIP, подключать ветку GitHub не требуется.

Для веб-приложения задай команду запуска `sh scripts/start-hosted.sh`. Включи HTTPS Only. Если выбранный тариф поддерживает Always On, включи его на время показа. Проверка готовности — `/ready`.

| Параметр приложения | Значение |
| --- | --- |
| SCM_DO_BUILD_DURING_DEPLOYMENT | true для установки пакетов из requirements.txt |
| ENVIRONMENT, DEBUG | production и false |
| PORT | 8000 |
| JWT_SECRET | Отдельный случайный секрет, одинаковый при повторных запусках |
| DATABASE_URL | Строка PostgreSQL с драйвером postgresql+asyncpg |
| ALEMBIC_DATABASE_URL | Та же БД с драйвером postgresql+psycopg2 |
| TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_SESSION | Данные выделенного аккаунта для чтения публичных каналов |
| NVIDIA_API_KEY | Ключ классификатора |

Храни секреты в настройках хоста. Для PostgreSQL настрой TLS с проверкой сертификата и разреши доступ только приложению. Не открывай БД всему интернету. При переносе Telegram-сессии исключи её одновременное использование на другом хосте.

## Выпуск и проверка

После создания и настройки ресурсов проверь текущую подписку и задай переменные RESOURCE_GROUP и WEBAPP для целевого приложения.

```bash
az account show --query '{subscription:name,state:state}'
az webapp deploy --resource-group "$RESOURCE_GROUP" --name "$WEBAPP" --src-path .local/myuni-azure.zip --type zip
```

Дождись успешного ответа на `/ready`, открой главную страницу и выполни [контрольный сбор](defense-checks.md). Проверка базы не охватывает исходящие соединения Telegram и NVIDIA. Сохрани предыдущий архив для отката приложения. Перед изменениями схемы отдельно проверь возможность восстановления БД.

[Документация Microsoft по ZIP-деплою](https://learn.microsoft.com/en-us/azure/app-service/deploy-zip) и [ограничениям расходов](https://learn.microsoft.com/en-us/azure/cost-management-billing/manage/spending-limit).
