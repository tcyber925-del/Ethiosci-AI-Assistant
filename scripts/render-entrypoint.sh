#!/usr/bin/env sh
set -e

# Rewrite Render's provided DATABASE_URL (postgresql://) into the asyncpg dialect
# the app expects (postgresql+asyncpg://). Derive DATABASE_SYNC_URL from it.
if [ -n "${DATABASE_URL:-}" ] && ! printf '%s' "$DATABASE_URL" | grep -Eq '^postgres(ql)?\+asyncpg://'; then
  DATABASE_URL=$(printf '%s' "$DATABASE_URL" | sed 's#^postgresql://#postgresql+asyncpg://#; s#^postgres://#postgresql+asyncpg://#')
  export DATABASE_URL
fi
if [ -z "${DATABASE_SYNC_URL:-}" ] && [ -n "${DATABASE_URL:-}" ]; then
  DATABASE_SYNC_URL=$(printf '%s' "$DATABASE_URL" | sed 's#^postgresql+asyncpg://#postgresql://#')
  export DATABASE_SYNC_URL
fi

# DNS preflight: new instances can hit transient resolver failures; resolve the
# database host with retries and log the outcome. Every lookup is bounded with
# `timeout`: on a cold resolver getent can block for minutes, and an unbounded
# call means the retry loop never runs (observed: ~3.5 min of silent boot).
if [ -n "${DATABASE_URL:-}" ]; then
  DB_HOST=$(printf '%s' "$DATABASE_URL" | sed -E 's#^[a-z+]+://[^@]*@([^:/]+).*#\1#')
  PREFLIGHT_TIMEOUT="${DNS_PREFLIGHT_TIMEOUT:-5}"
  PREFLIGHT_ATTEMPTS="${DNS_PREFLIGHT_ATTEMPTS:-6}"
  PREFLIGHT_SLEEP="${DNS_PREFLIGHT_SLEEP:-5}"

  attempt=0
  while :; do
    if resolved=$(timeout "$PREFLIGHT_TIMEOUT" getent ahostsv4 "$DB_HOST" 2>/dev/null); then
      break
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -ge "$PREFLIGHT_ATTEMPTS" ]; then
      echo "DNS_PREFLIGHT_FAIL host=$DB_HOST after $attempt attempts"
      exit 1
    fi
    echo "DNS_PREFLIGHT_RETRY host=$DB_HOST attempt=$attempt"
    sleep "$PREFLIGHT_SLEEP"
  done
  echo "DNS_PREFLIGHT_OK host=$DB_HOST ips=$(printf '%s\n' "$resolved" | awk '{print $1}' | sort -u | tr '\n' ',')"

  # Diagnostic only: a Telegram outage must not block the API from booting.
  if ! timeout "$PREFLIGHT_TIMEOUT" getent ahostsv4 api.telegram.org >/dev/null 2>&1; then
    echo "DNS_PREFLIGHT_WARN host=api.telegram.org"
  fi
fi

exec "$@"
