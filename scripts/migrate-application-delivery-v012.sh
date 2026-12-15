#!/usr/bin/env bash
set -euo pipefail

# v0.12.0 application-delivery migrations. Both are additive and re-runnable.
# PostgreSQL init scripts are not replayed for an existing Docker volume.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d pipelines -v ON_ERROR_STOP=1' \
  < services/pipeline-service/migrations/0003_application_delivery.sql

docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d deployments -v ON_ERROR_STOP=1' \
  < services/deployment-service/migrations/0002_application_delivery.sql
