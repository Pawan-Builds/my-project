#!/usr/bin/env bash
set -euo pipefail

command -v docker >/dev/null 2>&1 || { echo "docker is required" >&2; exit 127; }

POSTGRES_VOLUME="${BYOC_POSTGRES_VOLUME:-byoc-platform-local_postgres_data}"
REDIS_VOLUME="${BYOC_REDIS_VOLUME:-byoc-platform-local_redis_data}"
KEYCLOAK_VOLUME="${BYOC_KEYCLOAK_VOLUME:-byoc-platform-local_keycloak_data}"
if [[ -f .env ]]; then
  # Read only the three non-secret volume-name values.
  for key in BYOC_POSTGRES_VOLUME BYOC_REDIS_VOLUME BYOC_KEYCLOAK_VOLUME; do
    value="$(sed -n "s/^${key}=//p" .env | tail -n 1 | tr -d '\r' | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//")"
    if [[ -n "$value" ]]; then printf -v "$key" '%s' "$value"; fi
  done
  POSTGRES_VOLUME="${BYOC_POSTGRES_VOLUME:-$POSTGRES_VOLUME}"
  REDIS_VOLUME="${BYOC_REDIS_VOLUME:-$REDIS_VOLUME}"
  KEYCLOAK_VOLUME="${BYOC_KEYCLOAK_VOLUME:-$KEYCLOAK_VOLUME}"
fi

echo "== Compose services =="
docker compose ps
echo
echo "== Persistent volume mapping =="
for volume in "$POSTGRES_VOLUME" "$REDIS_VOLUME" "$KEYCLOAK_VOLUME"; do
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    printf 'present: %s\n' "$volume"
  else
    printf 'MISSING: %s\n' "$volume"
  fi
done
echo
echo "== Organization database counts (no personal data) =="
docker compose exec -T postgres sh -lc \
  'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d organizations -c "SELECT (SELECT count(*) FROM organizations) AS organizations, (SELECT count(*) FROM organization_memberships) AS memberships, (SELECT count(*) FROM user_workspace_preferences) AS workspace_preferences;"'
echo
echo "If the counts are non-zero but the dashboard shows no workspace, check that the Keycloak account is the same account and that the Organizations API returns memberships for its OIDC subject."
echo "Never run 'docker compose down -v' on a database containing customer or workspace data."
