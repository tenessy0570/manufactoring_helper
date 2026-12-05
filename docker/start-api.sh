#!/bin/sh
set -eu

API_WORKERS="${API_WORKERS:-2}"
case "$API_WORKERS" in
    *[!0-9]*) echo "API_WORKERS must be a positive integer" >&2; exit 1 ;;
esac
if ! [ "$API_WORKERS" -gt 0 ]; then
    echo "API_WORKERS must be a positive integer" >&2
    exit 1
fi

alembic upgrade head
exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --workers "$API_WORKERS"
