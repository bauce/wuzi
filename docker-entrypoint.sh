#!/bin/sh
set -eu

case "${AUTO_MIGRATE:-true}" in
  true|TRUE|1)
    echo "[entrypoint] Running database migrations (alembic upgrade head)..."
    alembic upgrade head
    ;;
  *)
    echo "[entrypoint] AUTO_MIGRATE=${AUTO_MIGRATE}, skipping alembic upgrade."
    ;;
esac

if [ -n "${ADMIN_USERNAME:-}" ] && [ -n "${ADMIN_PASSWORD:-}" ]; then
  echo "[entrypoint] Ensuring initial admin user from environment..."
  python -m app.security --ensure-admin
fi

echo "[entrypoint] Starting uvicorn on 0.0.0.0:${PORT:-8000} (workers=${WORKERS:-2})..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers "${WORKERS:-2}" \
  --proxy-headers \
  --forwarded-allow-ips="*"
