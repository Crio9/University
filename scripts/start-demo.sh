#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
demo_env=${MYUNI_DEMO_ENV_FILE:-.env.demo}
if [[ ! -f "$demo_env" ]]; then
  (
    umask 077
    set -o noclobber
    cat > "$demo_env" <<EOF
ENVIRONMENT=production
DEBUG=false
STUDENT_DEMO=true
POSTGRES_USER=uni
POSTGRES_DB=uni_service
POSTGRES_PASSWORD=$(openssl rand -hex 24)
JWT_SECRET=$(openssl rand -hex 32)
BACKEND_PORT=18002
NVIDIA_API_KEY=
EOF
  )
fi
docker_cli=(docker)
if ! docker info >/dev/null 2>&1; then
  docker_cli=(sudo docker)
fi
compose=("${docker_cli[@]}" compose --env-file "$demo_env" -p "${MYUNI_DEMO_PROJECT:-myuni-defense-demo}")
"${compose[@]}" config --quiet
"${compose[@]}" up -d --wait db
"${compose[@]}" run --rm --no-deps --build -T backend sh -ec 'alembic upgrade head && python -m scripts.prepare_demo'
"${compose[@]}" up -d --no-build --wait backend
address=$("${compose[@]}" port backend 8000)
echo "Студенческая площадка: http://$address/"
