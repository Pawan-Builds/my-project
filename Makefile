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
	python scripts/run_provisioning_postgres_gate_v043.py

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

# v0.34.0: live acceptance gates for PostgreSQL schema contracts, Kubernetes
# execution isolation/Cilium FQDN egress, provider identity/CRUD canaries, and
# deployment recovery on disposable Docker/Kubernetes targets.
.PHONY: test-production-acceptance-v034 test-release-databases-v034 \
	acceptance-kubernetes-static-v034 acceptance-kubernetes-egress-v034 \
	acceptance-cloud-v034 acceptance-runtime-compose-v034 acceptance-runtime-kubernetes-v034 acceptance-runtime-helm-v034 \
	test-release-v034 test-postgres-migrations-v034

BYOC_ACCEPTANCE_REPORT_DIR ?= artifacts/acceptance
BYOC_CLOUD_PROVIDER ?=
BYOC_CLOUD_TARGET_ID ?=
BYOC_CLOUD_REGION ?=
BYOC_CLOUD_PROFILE ?=
BYOC_DOCKER_CONTEXT ?=
BYOC_DOCKER_PROBE_IMAGE ?=
BYOC_KUBERNETES_CONTEXT ?=
BYOC_KUBERNETES_PROBE_IMAGE ?=
BYOC_HELM_PROBE_IMAGE ?=
BYOC_EGRESS_PROBE_IMAGE ?=

# Tests are local/non-mutating; they do not create cloud resources or cluster pods.
test-production-acceptance-v034:
	python -m pytest -q scripts/tests/test_production_acceptance_v034.py scripts/tests/test_release_database_gate_v034.py

# Checks eight live PostgreSQL service DBs against the actual SQLAlchemy models.
# Connection strings must be supplied by your secret manager in BYOC_PROD_DB_URL_*.
test-release-databases-v034:
	python scripts/verify_release_databases_v034.py --environment production --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/database-schema-gate.json

acceptance-kubernetes-static-v034:
	@test -n "$(BYOC_KUBERNETES_CONTEXT)" || (echo "Set BYOC_KUBERNETES_CONTEXT to the exact cluster context" >&2; exit 2)
	python scripts/verify_kubernetes_execution_v034.py --context "$(BYOC_KUBERNETES_CONTEXT)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/kubernetes-static.json

# This creates one temporary pod; run only on an approved staging/acceptance cluster.
acceptance-kubernetes-egress-v034:
	@test -n "$(BYOC_KUBERNETES_CONTEXT)" || (echo "Set BYOC_KUBERNETES_CONTEXT" >&2; exit 2)
	@test -n "$(BYOC_EGRESS_PROBE_IMAGE)" || (echo "Set BYOC_EGRESS_PROBE_IMAGE to a reviewed sh+curl image pinned by sha256 digest" >&2; exit 2)
	python scripts/verify_kubernetes_execution_v034.py --context "$(BYOC_KUBERNETES_CONTEXT)" --execute-probe --confirm-context "$(BYOC_KUBERNETES_CONTEXT)" --probe-image "$(BYOC_EGRESS_PROBE_IMAGE)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/kubernetes-egress.json

# Creates and destroys a provider-native canary. The exact cloud target is repeated
# as an explicit confirmation string; provider identity is verified before Terraform.
acceptance-cloud-v034:
	@test -n "$(BYOC_CLOUD_PROVIDER)" -a -n "$(BYOC_CLOUD_TARGET_ID)" -a -n "$(BYOC_CLOUD_REGION)" || (echo "Set BYOC_CLOUD_PROVIDER, BYOC_CLOUD_TARGET_ID and BYOC_CLOUD_REGION" >&2; exit 2)
	python scripts/run_cloud_acceptance_v034.py --provider "$(BYOC_CLOUD_PROVIDER)" --target-id "$(BYOC_CLOUD_TARGET_ID)" --region "$(BYOC_CLOUD_REGION)" $(if $(BYOC_CLOUD_PROFILE),--profile "$(BYOC_CLOUD_PROFILE)",) --execute --confirm-target "$(BYOC_CLOUD_TARGET_ID)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/cloud-$(BYOC_CLOUD_PROVIDER).json

# Creates and removes temporary runtime workloads. Use an isolated staging context.
acceptance-runtime-compose-v034:
	@test -n "$(BYOC_DOCKER_CONTEXT)" -a -n "$(BYOC_DOCKER_PROBE_IMAGE)" || (echo "Set BYOC_DOCKER_CONTEXT and BYOC_DOCKER_PROBE_IMAGE (digest-pinned BusyBox with sh/httpd/wget)" >&2; exit 2)
	python scripts/verify_deployment_runtime_v034.py --runtime compose --target "$(BYOC_DOCKER_CONTEXT)" --probe-image "$(BYOC_DOCKER_PROBE_IMAGE)" --execute --confirm-target "$(BYOC_DOCKER_CONTEXT)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/runtime-compose.json

acceptance-runtime-kubernetes-v034:
	@test -n "$(BYOC_KUBERNETES_CONTEXT)" -a -n "$(BYOC_KUBERNETES_PROBE_IMAGE)" || (echo "Set BYOC_KUBERNETES_CONTEXT and BYOC_KUBERNETES_PROBE_IMAGE (digest-pinned unprivileged nginx image)" >&2; exit 2)
	python scripts/verify_deployment_runtime_v034.py --runtime kubernetes --target "$(BYOC_KUBERNETES_CONTEXT)" --probe-image "$(BYOC_KUBERNETES_PROBE_IMAGE)" --execute --confirm-target "$(BYOC_KUBERNETES_CONTEXT)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/runtime-kubernetes.json

acceptance-runtime-helm-v034:
	@test -n "$(BYOC_KUBERNETES_CONTEXT)" -a -n "$(BYOC_HELM_PROBE_IMAGE)" || (echo "Set BYOC_KUBERNETES_CONTEXT and BYOC_HELM_PROBE_IMAGE (digest-pinned unprivileged nginx image listening on port 8080)" >&2; exit 2)
	python scripts/verify_deployment_runtime_v034.py --runtime helm --target "$(BYOC_KUBERNETES_CONTEXT)" --probe-image "$(BYOC_HELM_PROBE_IMAGE)" --execute --confirm-target "$(BYOC_KUBERNETES_CONTEXT)" --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/runtime-helm.json

test-postgres-migrations-v034:
	@test -n "$$BYOC_RELEASE_TEST_ADMIN_DATABASE_URL" || (echo "Set BYOC_RELEASE_TEST_ADMIN_DATABASE_URL to a disposable PostgreSQL admin URL with CREATEDB permission" >&2; exit 2)
	@test -n "$$BYOC_RELEASE_TEST_ADMIN_HOST_CONFIRM" || (echo "Set BYOC_RELEASE_TEST_ADMIN_HOST_CONFIRM to the exact disposable database host" >&2; exit 2)
	@test -n "$$BYOC_RELEASE_TEST_ADMIN_DATABASE_CONFIRM" || (echo "Set BYOC_RELEASE_TEST_ADMIN_DATABASE_CONFIRM to the exact disposable admin database name" >&2; exit 2)
	@test "$$BYOC_RELEASE_TEST_INSTANCE_DISPOSABLE" = "true" || (echo "Set BYOC_RELEASE_TEST_INSTANCE_DISPOSABLE=true only for a disposable PostgreSQL instance" >&2; exit 2)
	python scripts/run_postgres_release_migrations_v034.py --json-report $(BYOC_ACCEPTANCE_REPORT_DIR)/postgres-migrations.json

test-release-v034: test-release-v033 test-production-acceptance-v034 test-postgres-migrations-v034
	python -m py_compile scripts/verify_release_databases_v034.py scripts/run_postgres_release_migrations_v034.py scripts/verify_kubernetes_execution_v034.py scripts/run_cloud_acceptance_v034.py scripts/verify_deployment_runtime_v034.py
	bash -n scripts/apply_execution_egress_v033.sh

# v0.35.0: immutable offsite PostgreSQL backup set, KMS + age encryption,
# S3 Object Lock COMPLIANCE retention and a full eight-database restore drill.
.PHONY: test-offsite-backup-v035 validate-production-terraform-v035 \
	offsite-backup-v035 offsite-restore-drill-v035 test-release-v035

BYOC_BACKUP_BUCKET ?=
BYOC_BACKUP_KMS_KEY_ID ?=
BYOC_BACKUP_REGION ?=
BYOC_AGE_RECIPIENT ?=
BYOC_BACKUP_PROFILE ?=
BYOC_BACKUP_INDEX_KEY ?=
BYOC_BACKUP_INDEX_VERSION_ID ?=

# Uses in-memory fakes only. No AWS or database credentials are required.
test-offsite-backup-v035:
	python -m pytest -q scripts/tests/test_offsite_backup_v035.py

# Formatting and provider-schema validation; Terraform init runs with no backend.
validate-production-terraform-v035:
	terraform fmt -check -recursive infra/acceptance infra/aws/production-backup-bucket-v035 services/provisioning-service/app/templates
	@set -e; for module in infra/acceptance/aws infra/acceptance/azure infra/acceptance/gcp infra/aws/production-backup-bucket-v035; do \
		echo "Validating $$module"; \
		terraform -chdir=$$module init -backend=false -input=false; \
		terraform -chdir=$$module validate; \
	done

offsite-backup-v035:
	@test -n "$(BYOC_BACKUP_BUCKET)" -a -n "$(BYOC_BACKUP_KMS_KEY_ID)" -a -n "$(BYOC_BACKUP_REGION)" -a -n "$(BYOC_AGE_RECIPIENT)" || (echo "Set BYOC_BACKUP_BUCKET, BYOC_BACKUP_KMS_KEY_ID, BYOC_BACKUP_REGION and BYOC_AGE_RECIPIENT" >&2; exit 2)
	@test "$(BYOC_PLATFORM_BACKUP_QUIESCED)" = "true" || (echo "Set BYOC_PLATFORM_BACKUP_QUIESCED=true only after maintenance mode and worker drain" >&2; exit 2)
	BYOC_PLATFORM_BACKUP_QUIESCED=true python scripts/offsite_backup_v035.py --bucket "$(BYOC_BACKUP_BUCKET)" --kms-key-id "$(BYOC_BACKUP_KMS_KEY_ID)" --region "$(BYOC_BACKUP_REGION)" --age-recipient "$(BYOC_AGE_RECIPIENT)" $(if $(BYOC_BACKUP_PROFILE),--profile "$(BYOC_BACKUP_PROFILE)",) --execute --confirm-bucket "$(BYOC_BACKUP_BUCKET)"

offsite-restore-drill-v035:
	@test -n "$(BYOC_BACKUP_BUCKET)" -a -n "$(BYOC_BACKUP_KMS_KEY_ID)" -a -n "$(BYOC_BACKUP_REGION)" -a -n "$(BYOC_BACKUP_INDEX_KEY)" -a -n "$(BYOC_BACKUP_INDEX_VERSION_ID)" || (echo "Set backup bucket/key/region and the exact index key/version ID from a successful backup" >&2; exit 2)
	python scripts/restore_offsite_backup_v035.py --bucket "$(BYOC_BACKUP_BUCKET)" --kms-key-id "$(BYOC_BACKUP_KMS_KEY_ID)" --region "$(BYOC_BACKUP_REGION)" --index-key "$(BYOC_BACKUP_INDEX_KEY)" --index-version-id "$(BYOC_BACKUP_INDEX_VERSION_ID)" $(if $(BYOC_BACKUP_PROFILE),--profile "$(BYOC_BACKUP_PROFILE)",) --execute --confirm-index-key "$(BYOC_BACKUP_INDEX_KEY)"

test-release-v035: test-release-v034 test-offsite-backup-v035 validate-production-terraform-v035
	python -m py_compile scripts/offsite_backup_v035.py scripts/restore_offsite_backup_v035.py scripts/backup_platform_database.py scripts/restore_test_platform_database.py

# v0.36.0: authenticated low-cardinality service telemetry, readiness probes,
# SLO alerts, webhook routing and a local/staging Grafana operations stack.
.PHONY: test-observability-v036 validate-observability-v036 prepare-observability-v036 \
	up-observability-v036 down-observability-v036 logs-observability-v036 test-release-v036

OBSERVABILITY_COMPOSE := docker compose -f docker-compose.yml -f docker-compose.observability.yml --profile observability

test-observability-v036:
	python -m pytest -q packages/platform-common/tests/test_observability.py scripts/tests/test_prepare_observability_v036.py

validate-observability-v036:
	python scripts/validate_observability_config_v036.py
	$(OBSERVABILITY_COMPOSE) config --quiet

prepare-observability-v036:
	python scripts/prepare_observability_v036.py

# Starts the core platform and optional operations stack. It never removes data volumes.
up-observability-v036: validate-observability-v036 prepare-observability-v036
	$(OBSERVABILITY_COMPOSE) up -d

# Stop only the optional monitoring containers; named metrics data volumes are preserved.
down-observability-v036:
	$(OBSERVABILITY_COMPOSE) stop prometheus blackbox-exporter alertmanager grafana

logs-observability-v036:
	$(OBSERVABILITY_COMPOSE) logs -f --tail=150 prometheus blackbox-exporter alertmanager grafana

test-release-v036: test-release-v035 test-observability-v036 validate-observability-v036
	python -m py_compile scripts/prepare_observability_v036.py scripts/validate_observability_config_v036.py
	python -m compileall -q services packages scripts

# v0.37.0: secret/dependency/container scanning, image SBOMs and signed external
# penetration-test evidence verification. CI runs the networked scanners separately.
.PHONY: test-security-evidence-v037 validate-security-workflow-v037 \
	scan-compose-images-v037 verify-security-evidence-v037 test-release-v037 production-go-live-gate-v037

BYOC_PENTEST_EVIDENCE ?= security-evidence/byoc-pentest.json
BYOC_PENTEST_REPORT_PDF ?= security-evidence/byoc-pentest-report.pdf

test-security-evidence-v037:
	python -m pytest -q scripts/tests/test_verify_security_evidence_v037.py

validate-security-workflow-v037:
	python scripts/validate_security_workflow_v037.py
	bash -n scripts/scan_compose_images_v037.sh

scan-compose-images-v037:
	bash scripts/scan_compose_images_v037.sh

verify-security-evidence-v037:
	@test -n "$$BYOC_PENTEST_PUBLIC_KEY_B64" || (echo "Set BYOC_PENTEST_PUBLIC_KEY_B64 using the assessor's independently obtained public key" >&2; exit 2)
	@test -f "$(BYOC_PENTEST_EVIDENCE)" || (echo "Missing signed penetration-test evidence: $(BYOC_PENTEST_EVIDENCE)" >&2; exit 2)
	@test -f "$(BYOC_PENTEST_REPORT_PDF)" || (echo "Missing original penetration-test PDF: $(BYOC_PENTEST_REPORT_PDF)" >&2; exit 2)
	python scripts/verify_security_evidence_v037.py --evidence "$(BYOC_PENTEST_EVIDENCE)" --report-pdf "$(BYOC_PENTEST_REPORT_PDF)"

test-release-v037: test-release-v036 test-security-evidence-v037 validate-security-workflow-v037
	python -m py_compile scripts/verify_security_evidence_v037.py scripts/validate_security_workflow_v037.py
	python -m compileall -q services packages scripts

# This is the explicit final promotion gate. It requires a real, signed independent
# penetration-test report; unit tests alone must not mark the platform security-approved.
production-go-live-gate-v037: test-release-v037 verify-security-evidence-v037


# v0.38.0: customer-owned AWS/Azure/GCP billing export collectors and a safe,
# authenticated importer into the existing tenant-scoped FinOps daily ledger.
.PHONY: test-finops-connectors-v038 export-azure-finops-v038 export-gcp-finops-v038 import-finops-v038 test-release-v038

test-finops-connectors-v038:
	python -m pytest -q scripts/tests/test_finops_cloud_connectors_v038.py
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py tests/test_aws_cost_export.py

export-azure-finops-v038:
	@test -n "$(AZURE_SUBSCRIPTION_ID)" || (echo "Set AZURE_SUBSCRIPTION_ID to the exact customer subscription UUID" >&2; exit 2)
	python scripts/export-azure-cost-management-v038.py --subscription-id "$(AZURE_SUBSCRIPTION_ID)" $(if $(FINOPS_START),--start "$(FINOPS_START)",--days 30) $(if $(FINOPS_END),--end "$(FINOPS_END)",) --output "$(or $(FINOPS_EXPORT_FILE),byoc-azure-daily-spend.json)"

export-gcp-finops-v038:
	@test -n "$(GCP_BILLING_PROJECT_ID)" -a -n "$(GCP_BILLING_TABLE)" -a -n "$(GCP_BILLING_ACCOUNT_ID)" || (echo "Set GCP_BILLING_PROJECT_ID, GCP_BILLING_TABLE and GCP_BILLING_ACCOUNT_ID" >&2; exit 2)
	python scripts/export-gcp-billing-bigquery-v038.py --billing-project-id "$(GCP_BILLING_PROJECT_ID)" --table "$(GCP_BILLING_TABLE)" --billing-account-id "$(GCP_BILLING_ACCOUNT_ID)" $(if $(FINOPS_START),--start "$(FINOPS_START)",--days 30) $(if $(FINOPS_END),--end "$(FINOPS_END)",) --output "$(or $(FINOPS_EXPORT_FILE),byoc-gcp-daily-spend.json)"

import-finops-v038:
	@test -n "$(FINOPS_EXPORT_FILE)" -a -n "$(FINOPS_ORG_ID)" -a -n "$(BYOC_FINOPS_API_BASE_URL)" || (echo "Set FINOPS_EXPORT_FILE, FINOPS_ORG_ID and BYOC_FINOPS_API_BASE_URL" >&2; exit 2)
	python scripts/import-finops-spend-v038.py --input "$(FINOPS_EXPORT_FILE)" --org-id "$(FINOPS_ORG_ID)" --api-base-url "$(BYOC_FINOPS_API_BASE_URL)"

test-release-v038: test-release-v037 test-finops-connectors-v038
	python -m py_compile scripts/finops_cloud_common_v038.py scripts/export-azure-cost-management-v038.py scripts/export-gcp-billing-bigquery-v038.py scripts/import-finops-spend-v038.py
	python -m compileall -q services packages scripts

# v0.39.0: restore usable interactive console previews without weakening API-side
# entitlement checks; add service readiness and dashboard-control diagnostics.
.PHONY: test-console-ui-v039 test-release-v039

test-console-ui-v039:
	cd web/dashboard && npm run check:routes && npm run check:product && npm run check:interactivity

test-release-v039: test-release-v038 test-console-ui-v039 dashboard-check
	python -m compileall -q services packages scripts


.PHONY: test-finops-signal-lifecycle-v040 test-release-v040

test-finops-signal-lifecycle-v040:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py

test-release-v040: test-release-v039 test-finops-signal-lifecycle-v040
	python -m compileall -q services packages scripts
	ruff check services/architecture-advisor-service/app/finops.py services/architecture-advisor-service/tests/test_finops.py


# v0.41.0: tenant-scoped, audited FinOps CSV spend exports.
.PHONY: test-finops-spend-export-v041 test-release-v041

test-finops-spend-export-v041:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py -k "spend_csv_export"

test-release-v041: test-release-v040 test-finops-spend-export-v041
	python -m compileall -q services packages scripts
	ruff check services/architecture-advisor-service/app/finops.py services/architecture-advisor-service/tests/test_finops.py


# v0.42.0: audited, bounded FinOps cost allocation and showback reports.
.PHONY: test-finops-cost-allocation-v042 test-release-v042

test-finops-cost-allocation-v042:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py
	python -m compileall -q services/architecture-advisor-service/app services/architecture-advisor-service/tests

test-release-v042: test-release-v041 test-finops-cost-allocation-v042
	ruff check services/architecture-advisor-service/app/finops.py services/architecture-advisor-service/app/schemas.py services/architecture-advisor-service/tests/test_finops.py
	python -m compileall -q services packages scripts
	cd web/dashboard && npm run check:routes && npm run check:product && npm run check:interactivity


# v0.43.0: revised INR commercial catalogue, immutable checkout quote audit,
# and safe replay of idempotent orders after published price changes.
.PHONY: test-commercial-pricing-v043 test-release-v043

test-commercial-pricing-v043:
	cd services/entitlements-service && python -m pytest -q
	python -m pytest -q scripts/tests/test_customer_acceptance_v0221.py scripts/tests/test_provisioning_postgres_gate_v043.py
	cd web/dashboard && npm run check:routes && npm run check:product && npm run check:interactivity

# The inherited release chain still runs the mandatory real PostgreSQL test.
# Locally it provisions and destroys its own disposable database; it never skips.
test-release-v043: test-release-v042 test-commercial-pricing-v043
	ruff check services packages scripts
	python -m compileall -q services packages scripts
	cd web/dashboard && npm run lint && npm run build

# v0.44.0: immutable FinOps cost-impact review bound to the saved Terraform plan hash.
.PHONY: migrate-provisioning-v044 test-finops-change-impact-v044 validate-provisioning-migration-v044 test-release-v044

# Apply only after an explicit target database URL is supplied. The migration is additive.
migrate-provisioning-v044:
	bash -n scripts/migrate_provisioning_cost_review_v044.sh
	./scripts/migrate_provisioning_cost_review_v044.sh

test-finops-change-impact-v044:
	cd services/architecture-advisor-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_finops.py -k internal_change_impact
	cd services/provisioning-service && PYTHONPATH=$$PWD:../../packages/platform-common python -m pytest -q tests/test_provisioning_service.py
	python -m compileall -q services/architecture-advisor-service/app services/provisioning-service/app

validate-provisioning-migration-v044:
	bash -n scripts/migrate_provisioning_cost_review_v044.sh
	python scripts/validate_provisioning_migration_v044.py
	python -m pytest -q scripts/tests/test_provisioning_cost_review_migration_v044.py scripts/tests/test_provisioning_postgres_gate_v043.py

test-release-v044: test-release-v043 test-finops-change-impact-v044 validate-provisioning-migration-v044
	BYOC_PROVISIONING_MIGRATION_MAX=10 python scripts/run_provisioning_postgres_gate_v043.py
	ruff check services/architecture-advisor-service/app/finops.py services/architecture-advisor-service/app/schemas.py services/architecture-advisor-service/tests/test_finops.py services/provisioning-service/app/db.py services/provisioning-service/app/main.py services/provisioning-service/app/worker.py services/provisioning-service/app/schemas.py services/provisioning-service/app/config.py services/provisioning-service/tests/test_provisioning_service.py scripts/run_provisioning_postgres_gate_v043.py scripts/validate_provisioning_migration_v044.py
	python -m compileall -q services packages scripts
	cd web/dashboard && npm run lint && npm run build

# v0.45.0: customer-facing, API-derived launch readiness and onboarding evidence.
.PHONY: test-customer-launch-readiness-v045 test-release-v045

test-customer-launch-readiness-v045:
	cd web/dashboard && npm run check:routes && npm run check:product && npm run check:interactivity && npm run check:onboarding
	python -m pytest -q scripts/tests/test_customer_launch_readiness_v045.py

test-release-v045: test-release-v044 test-customer-launch-readiness-v045
	ruff check services packages scripts
	python -m compileall -q services packages scripts
	cd web/dashboard && npm run lint && npm run build
