#!/usr/bin/env sh
# ---------------------------------------------------------------------------
# Groundskeeper™ (v2), container entrypoint
# Runs on every container start: wait for DB, apply migrations, seed data.
# ---------------------------------------------------------------------------
set -e

DB_HOST="${POSTGRES_HOST:-db}"
DB_PORT="${POSTGRES_PORT:-5432}"
REDIS_HOST_PORT="${REDIS_HOST:-redis}"

# Only the web/celery roles need to wait + migrate; default to "web".
ROLE="${CONTAINER_ROLE:-web}"

echo "[entrypoint] role=${ROLE}"

wait_for() {
    host="$1"; port="$2"; name="$3"
    echo "[entrypoint] waiting for ${name} at ${host}:${port}..."
    until nc -z "${host}" "${port}" 2>/dev/null; do
        sleep 1
    done
    echo "[entrypoint] ${name} is up."
}

wait_for "${DB_HOST}" "${DB_PORT}" "PostgreSQL"

if [ "${ROLE}" = "web" ]; then
    echo "[entrypoint] makemigrations..."
    python manage.py makemigrations --noinput

    echo "[entrypoint] migrate..."
    python manage.py migrate --noinput

    echo "[entrypoint] collectstatic..."
    python manage.py collectstatic --noinput || true

    echo "[entrypoint] seed_reference_data..."
    python manage.py seed_reference_data

    echo "[entrypoint] seed_accounts..."
    python manage.py seed_accounts
fi

echo "[entrypoint] starting: $*"
exec "$@"
