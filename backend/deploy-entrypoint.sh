#!/bin/sh
# Starts one of the containers. First argument: web | worker | beat
set -eu

# Refuse to start on unsafe production settings (see "Production safety" in the README).
python manage.py check

case "${1:-web}" in
  web)
    if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then python manage.py migrate --noinput; fi
    python manage.py collectstatic --noinput --clear >/dev/null
    exec gunicorn config.wsgi:application -c gunicorn.conf.py
    ;;
  worker)
    exec celery -A config worker -l "${CELERY_LOG_LEVEL:-info}" --concurrency "${CELERY_CONCURRENCY:-2}" --max-tasks-per-child 200
    ;;
  beat)
    exec celery -A config beat -l "${CELERY_LOG_LEVEL:-info}" --schedule /tmp/celerybeat-schedule
    ;;
  *)
    exec "$@"
    ;;
esac
