# Local development on Ubuntu — v0.2.0

## Prerequisites

- Ubuntu 24.04 LTS or 26.04 LTS.
- Docker Engine + Docker Compose plugin.
- Python 3.13 recommended; the source uses Python 3.12+ syntax.
- Node.js 26 LTS and npm.
- Git.

## Bootstrap

```bash
cp .env.example .env
# Change local-only passwords and INTERNAL_SERVICE_KEY before first start.

python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

cd web/dashboard
npm install
cd ../..
```

`requirements-dev.txt` installs the shared `packages/platform-common` module in editable mode. Each microservice still owns its own runtime and container image.

## Start local dependencies and services

```bash
docker compose up --build -d
docker compose ps
```

Keycloak imports the local `byoc-local` realm on first startup and stores its development data in the `keycloak_data` volume.

## Sign-up and workspace creation

1. Visit http://localhost:3000.
2. Explore the catalogue without signing in.
3. Click **Create account** to open Keycloak registration.
4. After registration, return to the dashboard.
5. Create an organization in the Architecture Advisor section.
6. The first member is assigned `owner`; the organization service requests a 30-day Growth trial from the entitlement service.
7. Use the selected workspace to generate personalized recommendations.

Local realm settings intentionally disable email verification. This is not acceptable for production. Production configuration must use HTTPS, verified email, MFA policy, a hardened IdP database, backups, admin access controls and a tested recovery process.

## Local endpoints

- Dashboard: http://localhost:3000
- Keycloak: http://localhost:8088
- Keycloak admin: http://localhost:8088/admin
- Catalogue API: http://localhost:8001
- Advisor API: http://localhost:8002
- Entitlements API: http://localhost:8003
- Organization API: http://localhost:8004

## Tests

```bash
make test
```

Expected v0.2.0 suites: platform-common OIDC tests, catalog tests, entitlement tests, organization/tenant tests, and authenticated Advisor tests.

## Existing v0.1 PostgreSQL volume

If reusing a v0.1 volume, init scripts do not run again. Create the additional organization database if it is missing:

```bash
docker compose up -d postgres
docker compose exec postgres psql -U byoc -d postgres -c "\\l"
# Only if organizations is absent:
docker compose exec postgres psql -U byoc -d postgres -c "CREATE DATABASE organizations;"
```

Do not delete the `postgres_data` volume to solve a missing database unless you intentionally want to destroy all local data.

## Common development commands

```bash
make up
make logs
make ps
make test
make lint
make dashboard-install
make dashboard-check
make down
```

`make down` retains named volumes. `docker compose down -v` deletes local databases and Keycloak development data; use it only when a full local reset is intended.
