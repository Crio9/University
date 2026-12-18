#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
umask 077
root="$PWD/.local/development"
mkdir -p "$root"
export PGDATA="$root/db"
if [[ ! -f "$PGDATA/PG_VERSION" ]]; then
  initdb -D "$PGDATA" --auth-local=trust --auth-host=reject --encoding=UTF8 --locale=C
fi
if ! pg_ctl status >/dev/null; then
  pg_ctl -l "$root/postgres.log" -o "-h '' -k '$root'" start
  trap 'pg_ctl stop -m fast' EXIT
fi
export DATABASE_URL="postgresql+asyncpg:///postgres?host=$root"
export ALEMBIC_DATABASE_URL="postgresql+psycopg2:///postgres?host=$root"
export ENVIRONMENT=development DEBUG=false STUDENT_DEMO=true STUDENT_PREPARED_CATALOG=false
if [[ ! -s "$root/secret" ]]; then openssl rand -hex 32 > "$root/secret"; fi
export JWT_SECRET="$(cat "$root/secret")"
alembic upgrade head
python -m scripts.prepare_demo
npm --prefix frontend run build
uvicorn app.main:app --host 127.0.0.1 --port 18002
