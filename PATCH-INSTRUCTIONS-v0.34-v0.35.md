# Apply BYOC v0.34 + v0.35

This is an incremental implementation patch against the v0.33 source baseline. It contains project files in their repository-relative locations; it is not a full project export.

1. From the project root, back up the repository and database, confirm `git status --short`, and create a commit or branch.
2. Extract `byoc-v0.34-v0.35-implementation.zip` into the repository root, or apply the included `PATCHES/byoc-v0.34-v0.35-implementation.patch` with `git apply --check` followed by `git apply`.
3. Activate `.venv`; configure a dedicated disposable PostgreSQL 14+ test instance with `CREATEDB` permission. Set the URL and all three safety confirmations before running the integrated release gate:

   ```bash
   source .venv/bin/activate
   export BYOC_RELEASE_TEST_ADMIN_DATABASE_URL='postgresql+psycopg://<test-user>:<password>@<test-host>:5432/<test-admin-db>'
   export BYOC_RELEASE_TEST_ADMIN_HOST_CONFIRM='<exact-test-host-from-the-URL>'
   export BYOC_RELEASE_TEST_ADMIN_DATABASE_CONFIRM='<exact-test-admin-db-from-the-URL>'
   export BYOC_RELEASE_TEST_INSTANCE_DISPOSABLE=true
   make test-release-v035
   ```

   The migration gate creates and drops eight unique temporary databases; it must not point at production. `test-release-v035` includes the v0.33 regression gate, v0.34 acceptance and PostgreSQL migration tests, the v0.35 backup/restore unit tests and Terraform module validation.
4. Follow `docs/operations/v0.34-v0.35-critical-readiness.md` for database, cluster, provider, runtime, bucket, backup and restore acceptance.

No cloud resources or live customer databases are modified by unit tests. Targets that create resources require explicit exact-target confirmation. Backup and restore require explicit execution confirmation, KMS/age setup, quiescence and isolated restore databases.

Production promotion is blocked until all live acceptance evidence is collected. The AWS/Azure/GCP canaries verify identity and basic storage-resource create/destroy only; they do not replace end-to-end tests of every customer provisioning template through the provisioning service.
