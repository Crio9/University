#!/bin/sh
set -eu

# Render provides one internal connection string for both SQLAlchemy drivers.
if [ -n "${RENDER_POSTGRES_URL:-}" ]; then
  case "$RENDER_POSTGRES_URL" in
    postgres://*|postgresql://*) db_address=${RENDER_POSTGRES_URL#*://} ;;
    *) echo "Invalid Render PostgreSQL URL" >&2; exit 1 ;;
  esac
  export DATABASE_URL="postgresql+asyncpg://$db_address"
  export ALEMBIC_DATABASE_URL="postgresql+psycopg2://$db_address"
  unset RENDER_POSTGRES_URL db_address
fi

: "${DATABASE_URL:?Set the application PostgreSQL URL}"
: "${ALEMBIC_DATABASE_URL:?Set the migration PostgreSQL URL}"

alembic upgrade head
python -m scripts.seed_tags
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
