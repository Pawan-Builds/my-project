#!/usr/bin/env bash
set -euo pipefail

# Additive migration only. Existing provisioning jobs, stacks, plans and state
# metadata remain intact. Safe to rerun after an interrupted deployment.
docker compose exec -T postgres sh -lc 'psql -U "$POSTGRES_USER" -d provisioning -v ON_ERROR_STOP=1' \
  < services/provisioning-service/migrations/0003_customer_delivery.sql
