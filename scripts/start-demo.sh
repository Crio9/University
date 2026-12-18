#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$root"
demo_env=${MYUNI_DEMO_ENV_FILE:-.env}
[[ "$demo_env" = /* ]] || demo_env="$root/$demo_env"
project=${MYUNI_DEMO_PROJECT:-myuni-defense-demo}
volume="${project}_postgres_data"

fail() {
  printf 'MyUni: %s\n' "$1" >&2
  exit 1
}

[[ -f "$root/compose.yaml" ]] || fail "Файл Compose не найден: $root/compose.yaml"
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || fail "Недопустимое имя проекта: $project"
if [[ -z ${MYUNI_DEMO_ENV_FILE:-} && -f "$root/.env.demo" ]]; then
  fail "Обнаружена прежняя конфигурация .env.demo. Используйте MYUNI_DEMO_ENV_FILE=.env.demo."
fi
env_dir=$(dirname -- "$demo_env")
[[ -d "$env_dir" ]] || fail "Каталог $env_dir не найден (файл настроек $demo_env)."
if [[ -e "$demo_env" || -L "$demo_env" ]]; then
  [[ -f "$demo_env" && -r "$demo_env" ]] || fail "Файл настроек недоступен для чтения: $demo_env"
fi

docker_cli=(docker)
if ! docker info >/dev/null 2>&1; then
  docker_cli=(sudo docker)
  "${docker_cli[@]}" info >/dev/null
fi

if [[ ! -f "$demo_env" ]]; then
  if "${docker_cli[@]}" volume inspect "$volume" >/dev/null 2>&1; then
    fail "Файл настроек $demo_env отсутствует, а проект $project уже использует том $volume. Укажите исходный файл через MYUNI_DEMO_ENV_FILE или выберите отдельный проект."
  fi
  port=${MYUNI_DEMO_PORT:-18002}
  if [[ ! "$port" =~ ^[1-9][0-9]{0,4}$ ]] || (( port > 65535 )); then
    fail "MYUNI_DEMO_PORT должен быть числом от 1 до 65535."
  fi
  postgres_password=$(openssl rand -hex 24)
  jwt_secret=$(openssl rand -hex 32)
  (
    umask 077
    set -o noclobber
    cat > "$demo_env" <<EOF
ENVIRONMENT=production
DEBUG=false
POSTGRES_USER=uni
POSTGRES_DB=uni_service
POSTGRES_PASSWORD=$postgres_password
JWT_SECRET=$jwt_secret
BACKEND_PORT=$port
NVIDIA_API_KEY=
EOF
  )
fi

# Compose normally gives inherited shell variables priority over --env-file.
compose_env=(env)
for key in COMPOSE_FILE COMPOSE_ENV_FILES COMPOSE_PROJECT_NAME COMPOSE_REMOVE_ORPHANS \
  POSTGRES_USER POSTGRES_DB POSTGRES_PASSWORD DATABASE_URL ALEMBIC_DATABASE_URL \
  BACKEND_PORT JWT_SECRET ACCESS_TOKEN_EXPIRE_MINUTES ENVIRONMENT DEBUG APP_NAME \
  STUDENT_DAILY_COLLECTION_LIMIT STUDENT_AI_COLLECTION_TIMEOUT_SECONDS TELEGRAM_API_ID TELEGRAM_API_HASH TELEGRAM_SESSION NVIDIA_API_KEY NVIDIA_BASE_URL NVIDIA_MODEL NVIDIA_TIMEOUT_SECONDS NVIDIA_MAX_RETRIES AI_PROCESSING_CONCURRENCY; do
  compose_env+=(-u "$key")
done
compose=("${compose_env[@]}" "${docker_cli[@]}" compose --project-directory "$root" \
  -f "$root/compose.yaml" --env-file "$demo_env" -p "$project")
"${compose[@]}" config --quiet
"${compose[@]}" up -d --no-recreate --wait db
db_id=$("${compose[@]}" ps -q db)
[[ -n "$db_id" ]] || fail "Не найден запущенный контейнер PostgreSQL проекта $project."
volume=$("${docker_cli[@]}" inspect --format \
  '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{if .Name}}{{.Name}}{{else}}{{.Source}}{{end}}{{end}}{{end}}' \
  "$db_id")
"${compose[@]}" run --rm --no-deps --build -T backend sh -ec '
  python -m scripts.check_demo_db "$1" "$2" "$3"
  alembic upgrade head
  python -m scripts.seed_tags
' prepare-demo "$project" "$volume" "$demo_env"
# PostgreSQL was checked above. Starting the API must not reconfigure its dependency.
"${compose[@]}" up -d --no-build --no-deps --wait backend
address=$("${compose[@]}" port backend 8000)
echo "Студенческая площадка: http://$address/"
