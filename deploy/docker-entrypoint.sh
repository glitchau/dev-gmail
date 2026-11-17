#!/bin/sh
# serve (default): run the database migrations, then the app on APP_HOST:PORT.
# Anything else runs as a command, e.g. `python -m app.cli create-admin`.
set -eu

if [ "${1:-serve}" = "serve" ]; then
  alembic upgrade head
  exec uvicorn app.main:app --host "${APP_HOST:-0.0.0.0}" --port "${PORT:-8000}" \
    --proxy-headers --forwarded-allow-ips "${TRUSTED_PROXIES:-127.0.0.1}" --no-server-header
fi
exec "$@"
