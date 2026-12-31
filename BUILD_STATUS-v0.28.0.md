# v0.28.0 build status

## Implemented

- Unique partial PostgreSQL index allowing at most one queued/running provisioning job per non-null stack.
- `lease_generation` fencing token and `lease_heartbeat_at` metadata.
- PostgreSQL heartbeat renewal using a conditional update that requires matching job ID, running state, token hash, generation and a lease expiry strictly later than the current time.
- Fenced terminal status writes and expired-apply reconciliation behavior.
- API conflict handling and stack-lane serialization for on-demand drift and scheduled compliance assessments.
- Transactional, fail-closed migration 0009; no automatic deletion/reordering of historical active jobs.
- PostgreSQL 16 release-validation job that applies all migrations and runs the integration test against the real database engine.

## Authoring validation performed

| Check | Result |
|---|---:|
| Complete provisioning-service suite | 93 passed, 1 skipped (PostgreSQL-only integration test) |
| Complete scripts suite | 75 passed |
| Focused execution/compliance/provisioning tests | 24 passed |
| Migration validator unit tests | 5 passed |
| Static migration validator | Passed |
| Python compileall | Passed |
| Workflow YAML and PostgreSQL job wiring | Passed |
| Git whitespace check | Passed |

The provisioning suite emitted 76 Python 3.12 SQLite datetime-adapter deprecation warnings. They are warnings, not suppressed test failures, and are not representative of the PostgreSQL production adapter. The focused execution/compliance/provisioning Make target passed 24 tests, and the migration validator unit tests passed 5 tests.

## Not run in this authoring environment

- Ruff was unavailable in the authoring container.
- No PostgreSQL server/psycopg driver or Docker runtime was available, so migration 0009 and the real PostgreSQL integration test were not executed here. The standard provisioning pytest run reports that test as skipped. The full-platform GitHub Actions workflow adds a PostgreSQL 16 service, applies every provisioning migration, then runs `test_postgres_execution_safety_v028.py` with a required database URL.
- No live customer cloud apply or worker-interruption drill was performed.

Run `make test-release-v028` locally with `BYOC_PROVISIONING_TEST_DATABASE_URL` pointing to a disposable PostgreSQL database; the Make target deliberately fails if that variable is missing rather than silently accepting a skipped PostgreSQL test. Then require the hosted `full-platform-release-validation` workflow (including its PostgreSQL migration job) to pass before merging or staging deployment. A green local SQLite suite alone is not sufficient.
