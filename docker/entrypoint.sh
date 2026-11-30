#!/bin/sh
set -eu

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  python manage.py migrate --noinput
  python manage.py ensure_bucket
  python manage.py collectstatic --noinput
fi

exec "$@"
