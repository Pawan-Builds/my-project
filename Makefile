.PHONY: up down logs ps migrate-architecture-v013 migrate-finops-v014 migrate-infrastructure-v08 migrate-provisioning-v09 migrate-provisioning-v010 migrate-provisioning-v011 migrate-provisioning-v015 migrate-provisioning-v016 migrate-provisioning-v017 migrate-provisioning-v018 migrate-provisioning-v019 migrate-entitlements-v020 migrate-application-delivery-v012 diagnose-provisioning check-env-v015 test-azure-provisioning test-gcp-provisioning test-governance test-compliance test-audit-integrity test-usage-metering migrate-organizations-v021 migrate-entitlements-v021 migrate-v021 ensure-local-volumes diagnose-workspace-persistence test-volume-persistence test-workspace-persistence test-freemium-billing prepare-gcp-adc-local validate-gcp-credentials test-application-delivery test test-provisioning test-common test-catalog test-entitlements test-advisor test-finops test-organizations test-github test-pipeline test-deployment test-infrastructure lint dashboard-install dashboard-check test-customer-acceptance-unit customer-acceptance-preflight customer-acceptance-customer customer-acceptance-paid test-release-v0221 migrate-organizations-v023 migrate-entitlements-v023 migrate-v023 test-billing-v023 test-release-v023 test-billing-cli-v023

migrate-architecture-v013:
	./scripts/migrate-architecture-v013.sh

migrate-finops-v014:
	./scripts/migrate-architecture-v013.sh
	./scripts/migrate-finops-v014.sh

migrate-infrastructure-v08:
	./scripts/migrate-infrastructure-v08.sh

migrate-provisioning-v09:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh

migrate-provisioning-v010:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh

migrate-provisioning-v011:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh


migrate-provisioning-v015:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh
	./scripts/migrate-provisioning-v015.sh

migrate-provisioning-v016:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh
	./scripts/migrate-provisioning-v015.sh
	./scripts/migrate-provisioning-v016.sh

migrate-provisioning-v017:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh
	./scripts/migrate-provisioning-v015.sh
	./scripts/migrate-provisioning-v016.sh
	./scripts/migrate-provisioning-v017.sh


migrate-provisioning-v018:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh
	./scripts/migrate-provisioning-v015.sh
	./scripts/migrate-provisioning-v016.sh
	./scripts/migrate-provisioning-v017.sh
	./scripts/migrate-provisioning-v018.sh

migrate-application-delivery-v012:
	./scripts/migrate-application-delivery-v012.sh

diagnose-provisioning:
	./scripts/diagnose-provisioning-runtime.sh

ensure-local-volumes:
	./scripts/ensure-local-volumes.sh

diagnose-workspace-persistence:
	./scripts/diagnose-workspace-persistence.sh

migrate-organizations-v021:
	./scripts/migrate-organizations-v021.sh

migrate-entitlements-v021:
	./scripts/migrate-entitlements-v021.sh

migrate-v021: migrate-organizations-v021 migrate-entitlements-v021

migrate-organizations-v023:
	./scripts/migrate-organizations-v023.sh

migrate-entitlements-v023:
	./scripts/migrate-entitlements-v023.sh

migrate-v023: migrate-organizations-v023 migrate-entitlements-v023

up: ensure-local-volumes
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f --tail=150

ps:
	docker compose ps

test-volume-persistence:
	python -m pytest -q scripts/tests/test_ensure_local_volumes.py

test-workspace-persistence:
	cd services/organization-service && python -m pytest -q tests/test_organizations.py

test-freemium-billing:
	cd services/entitlements-service && python -m pytest -q

test: test-common test-catalog test-entitlements test-organizations test-advisor test-github test-pipeline test-deployment test-infrastructure test-provisioning

# Make the shared package importable even before it has been installed editable.
REPO_ROOT := $(abspath .)
export PYTHONPATH := $(REPO_ROOT)/packages/platform-common:$(PYTHONPATH)

check-env-v015:
	python scripts/validate-env-v015.py

test-azure-provisioning:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_azure_provisioning.py

test-gcp-provisioning:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_gcp_provisioning.py

prepare-gcp-adc-local:
	./scripts/prepare-gcp-adc-local.sh

validate-gcp-credentials:
	python scripts/validate-gcp-credentials.py

test-common:
	python -m pytest -q packages/platform-common/tests

test-catalog:
	cd services/catalog-service && python -m pytest -q

test-entitlements:
	cd services/entitlements-service && python -m pytest -q

test-organizations:
	cd services/organization-service && python -m pytest -q

test-advisor:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q

test-finops:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py tests/test_aws_cost_export.py

lint:
	ruff check services packages

dashboard-install:
	cd web/dashboard && npm install

dashboard-check:
	cd web/dashboard && npm run lint && npm run build

test-github:
	cd services/github-integration-service && python -m pytest -q


test-pipeline:
	cd services/pipeline-service && python -m pytest -q


test-deployment:
	cd services/deployment-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q


test-infrastructure:
	cd services/infrastructure-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q


test-provisioning:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q

test-governance:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_governance.py

test-compliance:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_compliance.py tests/test_compliance_monitoring.py


test-application-delivery: test-pipeline test-deployment


migrate-provisioning-v019:
	./scripts/create-provisioning-db.sh
	./scripts/migrate-provisioning-v09.sh
	./scripts/migrate-provisioning-v010.sh
	./scripts/migrate-provisioning-v011.sh
	./scripts/migrate-provisioning-v015.sh
	./scripts/migrate-provisioning-v016.sh
	./scripts/migrate-provisioning-v017.sh
	./scripts/migrate-provisioning-v018.sh
	./scripts/migrate-provisioning-v019.sh


test-audit-integrity:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_audit_integrity.py


migrate-entitlements-v020:
	./scripts/migrate-entitlements-v020.sh

test-usage-metering:
	cd services/entitlements-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_usage_metering.py tests/test_entitlements.py


# Release gate: all backend service tests, persistent-volume checks, dashboard
# route/product-surface checks, TypeScript type-check and production build.
test-product-surface:
	cd web/dashboard && npm run check:routes && npm run check:product

test-customer-acceptance-unit:
	python -m pytest -q scripts/tests/test_customer_acceptance_v0221.py

# Live read-only acceptance checks. These targets do not mutate customer resources.
customer-acceptance-preflight:
	python scripts/customer_acceptance_v0221.py --mode preflight

customer-acceptance-customer:
	python scripts/customer_acceptance_v0221.py --mode customer

customer-acceptance-paid:
	python scripts/customer_acceptance_v0221.py --mode customer --require-paid

# Full automated release gate. Live customer acceptance remains a separate staging gate.
test-release-v022: test test-volume-persistence test-product-surface test-customer-acceptance-unit
	cd web/dashboard && npm run lint && npm run build

test-release-v0221: test-release-v022


# v0.23 billing and pricing validation. Razorpay network calls are mocked in unit tests.
test-billing-v023:
	cd services/entitlements-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_billing_v023.py tests/test_usage_metering.py tests/test_entitlements.py

test-billing-cli-v023:
	python -m pytest -q scripts/tests/test_billing_reconcile_v023.py

test-release-v023: test test-volume-persistence test-customer-acceptance-unit test-billing-cli-v023 test-billing-v023 test-product-surface
	cd web/dashboard && npm run lint && npm run build


# v0.24 full-platform release validation. These targets intentionally run the
# complete supported test surface instead of relying on per-service path filters.
.PHONY: lint-release-v024 compile-release-v024 test-scripts-v024 test-backend-v024 validate-terraform-v024 validate-compose-v024 build-containers-v024 test-release-v024 test-aws-staging-v027 validate-aws-bootstrap-v027 test-release-v027

lint-release-v024:
	ruff check services packages scripts

compile-release-v024:
	python -m compileall -q services packages scripts

test-scripts-v024:
	python -m pytest -q scripts/tests

test-backend-v024: lint-release-v024 compile-release-v024 test test-scripts-v024

validate-terraform-v024:
	terraform fmt -check -recursive services/provisioning-service/app/templates
	@set -eu; \
	for template in services/provisioning-service/app/templates/*.tf; do \
	  validation_dir="$$(mktemp -d)"; \
	  trap 'rm -rf "$$validation_dir"' EXIT; \
	  cp "$$template" "$$validation_dir/main.tf"; \
	  terraform -chdir="$$validation_dir" init -backend=false -input=false -no-color; \
	  terraform -chdir="$$validation_dir" validate -no-color; \
	  rm -rf "$$validation_dir"; \
	  trap - EXIT; \
	done

validate-compose-v024:
	docker compose config --quiet

build-containers-v024: validate-compose-v024
	docker compose build --parallel

# Full local gate. In CI these checks run as separate parallel jobs and are
# combined by full-platform-release-validation.yml.
test-release-v024: test-backend-v024 dashboard-check validate-terraform-v024 build-containers-v024


# v0.26.0: assert that all background worker containers have the required
# non-root, read-only, capability, tmpfs and kernel resource controls.
.PHONY: validate-worker-sandbox-v026 test-release-v026

validate-worker-sandbox-v026:
	python scripts/provisioning_worker_sandbox_check.py

test-release-v026: test-release-v024 validate-worker-sandbox-v026


# v0.27.0: verify exact AWS target role identity and a customer-owned,
# account-bound, private, versioned, encrypted and TLS-only S3 state backend.
.PHONY: test-aws-staging-v027 validate-aws-bootstrap-v027 test-release-v027

test-aws-staging-v027:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_aws_staging_assurance_v027.py tests/test_provisioning_service.py
	python -m pytest -q scripts/tests/test_aws_staging_preflight_v027.py

validate-aws-bootstrap-v027:
	python -m json.tool infra/aws/byoc-provisioning-sandbox-v0.10.json >/dev/null

test-release-v027: test-release-v026 test-aws-staging-v027 validate-aws-bootstrap-v027


# v0.28.0: durable provisioning execution. PostgreSQL enforces one active
# Terraform/governance operation per stack, and workers renew fenced leases.
.PHONY: test-provisioning-execution-v028 test-provisioning-postgres-v028 test-release-v028 validate-provisioning-migration-v028

test-provisioning-execution-v028:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_execution_safety_v028.py tests/test_compliance_monitoring.py tests/test_provisioning_service.py

validate-provisioning-migration-v028:
	python scripts/validate_provisioning_migration_v028.py
	python -m pytest -q scripts/tests/test_provisioning_migration_v028.py

test-provisioning-postgres-v028:
	@test -n "$$BYOC_PROVISIONING_TEST_DATABASE_URL" || (echo "ERROR: set BYOC_PROVISIONING_TEST_DATABASE_URL to a disposable, migrated PostgreSQL database; the release gate must not silently skip the real database test." >&2; exit 2)
	PYTHONPATH=services/provisioning-service:packages/platform-common python -m pytest -q services/provisioning-service/tests/test_postgres_execution_safety_v028.py

test-release-v028: test-release-v027 test-provisioning-execution-v028 validate-provisioning-migration-v028 test-provisioning-postgres-v028

# v0.29.0: constrain Terraform and provider-plugin child processes and keep
# transient plans/credentials in private ephemeral workspaces.
.PHONY: test-provisioning-sandbox-v029 test-release-v029

test-provisioning-sandbox-v029:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_execution_sandbox_v029.py tests/test_governance.py tests/test_provisioning_service.py

# The full PostgreSQL-backed v0.28 gate remains mandatory; v0.29 adds process
# sandbox regression tests without bypassing any existing release checks.
test-release-v029: test-release-v028 test-provisioning-sandbox-v029


# v0.30.0: per-command isolated Kubernetes execution, one-shot cloud credential
# handoff, private workspace mounts and a tokenless constrained runtime identity.
.PHONY: test-provisioning-isolated-runtime-v030 test-release-v030

test-provisioning-isolated-runtime-v030:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_kubernetes_execution_v030.py tests/test_credential_handoff_v030.py

test-release-v030: test-release-v029 test-provisioning-isolated-runtime-v030

# v0.31.0: enforce the reviewed Cilium FQDN allow-list, reject additive network
# policies, and safely clean abandoned workspace directories without Secret RBAC.
.PHONY: test-execution-security-v031 validate-execution-manifests-v031 test-release-v031

test-execution-security-v031:
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_execution_security_v031.py

validate-execution-manifests-v031:
	PYTHONPATH=services/provisioning-service:packages/platform-common python scripts/validate_execution_manifests_v031.py

test-release-v031: test-release-v030 test-execution-security-v031 validate-execution-manifests-v031

.PHONY: test-deployment-recovery-v032 test-backup-restore-v033 validate-cilium-egress-v033 test-release-v033

test-deployment-recovery-v032:
	cd services/deployment-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_deployment_service.py tests/test_recovery_sweeper.py tests/test_runtime_reconciliation_v032.py

test-backup-restore-v033:
	python -m pytest -q scripts/tests/test_backup_restore_v033.py

validate-cilium-egress-v033:
	bash -n scripts/apply_execution_egress_v033.sh
	python scripts/validate_execution_manifests_v031.py

test-release-v033: test-release-v031 test-deployment-recovery-v032 test-backup-restore-v033 validate-cilium-egress-v033
	python -m py_compile services/deployment-service/app/main.py services/deployment-service/app/db.py services/deployment-service/app/schemas.py services/deployment-service/app/agent.py services/deployment-service/app/adapters.py services/deployment-service/app/preview_sweeper.py scripts/backup_platform_database.py scripts/restore_test_platform_database.py
