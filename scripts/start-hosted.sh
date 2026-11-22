#!/bin/sh
set -eu

: "${DATABASE_URL:?Set the application PostgreSQL URL}"
: "${ALEMBIC_DATABASE_URL:?Set the migration PostgreSQL URL}"

alembic upgrade head
python -m scripts.prepare_demo
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
