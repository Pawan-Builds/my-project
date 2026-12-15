#!/usr/bin/env bash
set -euo pipefail

printf '\n== Compose service state ==\n'
docker compose ps -a postgres provisioning-service provisioning-worker

printf '\n== Provisioning worker DB / DNS probe ==\n'
docker compose exec -T provisioning-worker python - <<'PY'
import os
import socket
import sys
from sqlalchemy import create_engine, text

host = "provisioning-postgres"
try:
    addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, 5432, type=socket.SOCK_STREAM)})
    print(f"DNS OK: {host} -> {', '.join(addresses)}")
except OSError as exc:
    print(f"DNS FAILED: {host}: {exc}")
    sys.exit(2)

url = os.environ.get("DATABASE_URL", "")
if not url:
    print("DATABASE_URL is missing in provisioning-worker")
    sys.exit(3)
try:
    engine = create_engine(url, pool_pre_ping=True)
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    engine.dispose()
    print("DATABASE OK: provisioning worker can execute SELECT 1")
except Exception as exc:
    print(f"DATABASE FAILED: {type(exc).__name__}: {exc}")
    sys.exit(4)
PY

printf '\n== Provisioning API readiness ==\n'
curl --fail --show-error --silent http://localhost:8009/ready
printf '\n'

printf '\n== Provisioning worker recent logs ==\n'
docker compose logs --tail=80 provisioning-worker
