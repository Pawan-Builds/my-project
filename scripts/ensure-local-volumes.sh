#!/usr/bin/env bash
set -euo pipefail

# Load only simple KEY=value volume settings from .env; do not source arbitrary shell.
read_env_value() {
  local key="$1" fallback="$2" value
  value="${!key:-}"
  if [[ -n "$value" ]]; then printf '%s' "$value"; return; fi
  if [[ -f .env ]]; then
    value="$(sed -n "s/^${key}=//p" .env | tail -n 1 | tr -d '\r' | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//")"
    if [[ -n "$value" ]]; then printf '%s' "$value"; return; fi
  fi
  printf '%s' "$fallback"
}

ensure_volume() {
  local logical="$1" env_key="$2" fallback="$3" expected candidates count
  expected="$(read_env_value "$env_key" "$fallback")"
  if docker volume inspect "$expected" >/dev/null 2>&1; then
    echo "Using persistent Docker volume: $expected"
    return
  fi

  # Inspect both Compose labels and conventional project-prefixed names. Older
  # installations may have a volume name but no Compose labels.
  suffix="_$logical"
  candidates="$( { docker volume ls -q --filter "label=com.docker.compose.volume=${logical}" || true; docker volume ls -q | grep -E "${suffix}$" || true; } | sort -u | sed '/^$/d')"
  count="$(printf '%s\n' "$candidates" | sed '/^$/d' | wc -l | tr -d ' ')"
  if [[ "$count" -eq 1 ]]; then
    local candidate
    candidate="$(printf '%s\n' "$candidates" | sed -n '1p')"
    echo "ERROR: expected volume '$expected' is missing, but existing Compose volume '$candidate' was found for '$logical'." >&2
    echo "Your previous data may be in that volume. Add ${env_key}=${candidate} to .env, then rerun make up." >&2
    exit 1
  elif [[ "$count" -gt 1 ]]; then
    echo "ERROR: multiple existing volumes were found for '$logical'; refusing to guess and risk creating an empty workspace database." >&2
    printf '%s\n' "$candidates" >&2
    echo "Set ${env_key}=<the volume containing your data> in .env, then rerun make up." >&2
    exit 1
  fi

  local allow_empty
  allow_empty="$(read_env_value BYOC_ALLOW_EMPTY_DATA_VOLUMES false)"
  if [[ "$allow_empty" != "true" && "$allow_empty" != "1" && "$allow_empty" != "yes" ]]; then
    echo "ERROR: persistent volume '$expected' is missing and no existing volume could be identified." >&2
    echo "Refusing to create a blank replacement because it could make an existing workspace appear deleted." >&2
    echo "Inspect 'docker volume ls' and restore the original volume, or set BYOC_ALLOW_EMPTY_DATA_VOLUMES=true only for a confirmed fresh installation." >&2
    exit 1
  fi
  echo "Explicit fresh-install override enabled. Creating empty persistent volume: $expected"
  docker volume create "$expected" >/dev/null
}

ensure_volume postgres_data BYOC_POSTGRES_VOLUME byoc-platform-local_postgres_data
ensure_volume redis_data BYOC_REDIS_VOLUME byoc-platform-local_redis_data
ensure_volume keycloak_data BYOC_KEYCLOAK_VOLUME byoc-platform-local_keycloak_data
