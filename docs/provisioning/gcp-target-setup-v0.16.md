# GCP provisioning target setup — v0.16.0

This guide configures a Google Cloud target for the two fixed v0.16.0 templates:

- `secure_gcp_storage_bucket`
- `gcp_artifact_registry`

The platform uses Google Application Default Credentials (ADC) or Workload Identity Federation (WIF) as the *source identity*, then impersonates two different customer service accounts:

1. **Target service account** — create-only access in the customer workload project.
2. **State service account** — access to the customer-owned, pre-created GCS state bucket and state project metadata.

Do not create or upload service-account private-key JSON files. Do not put Google refresh tokens, service-account keys, or other credentials in `.env`. The local ADC file is kept under the ignored `secrets/gcp/` directory and is mounted read-only into the worker.

## 1. Enable APIs

For the target project:

```bash
gcloud services enable \
  cloudresourcemanager.googleapis.com \
  serviceusage.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  storage.googleapis.com \
  artifactregistry.googleapis.com \
  --project "$GCP_TARGET_PROJECT_ID"
```

For the separate state project:

```bash
gcloud services enable \
  cloudresourcemanager.googleapis.com \
  serviceusage.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  storage.googleapis.com \
  --project "$GCP_STATE_PROJECT_ID"
```

The GCP projects must be active and linked to a billing account. API enablement and IAM grants should be performed by the customer project administrator, not by an unrestricted BYOC worker identity.

## 2. Create the target and state service accounts

Create separate identities. The target service account must belong to the target project; the state service account must belong to the state project.

```bash
gcloud iam service-accounts create byoc-provisioner \
  --project "$GCP_TARGET_PROJECT_ID" \
  --display-name "BYOC create-only infrastructure provisioner"

gcloud iam service-accounts create byoc-tfstate \
  --project "$GCP_STATE_PROJECT_ID" \
  --display-name "BYOC Terraform state backend"
```

Record their emails:

```bash
export GCP_TARGET_SERVICE_ACCOUNT="byoc-provisioner@${GCP_TARGET_PROJECT_ID}.iam.gserviceaccount.com"
export GCP_STATE_SERVICE_ACCOUNT="byoc-tfstate@${GCP_STATE_PROJECT_ID}.iam.gserviceaccount.com"
```

Do not create service-account keys.

## 3. Grant target-project permissions

Create the custom role from the included definition:

```bash
gcloud iam roles create byocProvisioner \
  --project "$GCP_TARGET_PROJECT_ID" \
  --file infra/gcp/byoc-provisioner-custom-role.yaml
```

Grant it to the target service account:

```bash
gcloud projects add-iam-policy-binding "$GCP_TARGET_PROJECT_ID" \
  --member="serviceAccount:${GCP_TARGET_SERVICE_ACCOUNT}" \
  --role="projects/${GCP_TARGET_PROJECT_ID}/roles/byocProvisioner"
```

The custom role is intentionally create-only for the two shipped resource templates. It does not grant resource deletion or broad project administration. If a future release adds resources, the role should be reviewed and versioned before permissions are expanded.

## 4. Create and secure the customer-owned GCS state bucket

Choose a globally unique bucket name, for example `customer-byoc-tfstate-<unique-suffix>`. Create it in the state project and a location supported for your requirements.

```bash
export GCP_STATE_BUCKET="customer-byoc-tfstate-UNIQUE_SUFFIX"
export GCP_STATE_LOCATION="ASIA-SOUTH1"

gcloud storage buckets create "gs://${GCP_STATE_BUCKET}" \
  --project "$GCP_STATE_PROJECT_ID" \
  --location "$GCP_STATE_LOCATION" \
  --uniform-bucket-level-access \
  --public-access-prevention

gcloud storage buckets update "gs://${GCP_STATE_BUCKET}" --versioning
```

Confirm that Object Versioning, uniform bucket-level access, and Public Access Prevention are enabled before registering the target. The service checks all three, validates that the bucket's owning project number matches `GCP_STATE_PROJECT_ID`, and confirms list access beneath the configured state prefix.

Create a narrow project-metadata reader and bind it at the state-project scope:

```bash
gcloud iam roles create byocGcsStateProjectReader \
  --project "$GCP_STATE_PROJECT_ID" \
  --file infra/gcp/byoc-gcs-state-project-reader.yaml

gcloud projects add-iam-policy-binding "$GCP_STATE_PROJECT_ID" \
  --member="serviceAccount:${GCP_STATE_SERVICE_ACCOUNT}" \
  --role="projects/${GCP_STATE_PROJECT_ID}/roles/byocGcsStateProjectReader"
```

Create the state-bucket role and bind it only on the dedicated bucket:

```bash
gcloud iam roles create byocGcsStateBucketAccess \
  --project "$GCP_STATE_PROJECT_ID" \
  --file infra/gcp/byoc-gcs-state-bucket-role.yaml

gcloud storage buckets add-iam-policy-binding "gs://${GCP_STATE_BUCKET}" \
  --member="serviceAccount:${GCP_STATE_SERVICE_ACCOUNT}" \
  --role="projects/${GCP_STATE_PROJECT_ID}/roles/byocGcsStateBucketAccess"
```

This separates project metadata read from object state access: the project reader is bound at project scope and the object/bucket role is bound only to the state bucket. Keep this bucket dedicated to the relevant customer/target and protect it with your organization's backup and retention policies.

The GCS backend must use a pre-existing bucket, supports state locking, and recommends object versioning for recovery. BYOC uses the `default.tfstate` object under a tenant-scoped prefix and the separate state service account for backend access.

## 5. Configure source identity (local WSL testing)

For local development only, use ADC user credentials. Do not use an account with project Owner permissions if a narrower user can impersonate the two service accounts.

```bash
gcloud auth application-default login
./scripts/prepare-gcp-adc-local.sh
```

The helper copies the ADC configuration into `secrets/gcp/application_default_credentials.json` with file mode `0600`. `.gitignore` excludes `/secrets/`.

For local ADC, grant your developer identity permission to impersonate the target and state service accounts. The standard binding is `roles/iam.serviceAccountTokenCreator` on each service account. Apply the grants through your normal administrator-controlled IAM process.

Set these entries once in the existing ignored `.env`:

```dotenv
PROVISIONING_GCP_ENABLED=true
GCP_AUTH_MODE=adc
GOOGLE_APPLICATION_CREDENTIALS=/run/gcp/application_default_credentials.json
```

Validate the file without printing its contents:

```bash
python scripts/validate-gcp-credentials.py --file secrets/gcp/application_default_credentials.json --mode adc
```

The local ADC file contains a refresh token and is sensitive. Never commit it, paste it into a support ticket, or copy it into the browser/dashboard.

## 6. Configure source identity (hosted production)

Production must use `GCP_AUTH_MODE=workload_identity` and a Google `external_account` credential configuration. The source can be AWS workload identity, an OIDC provider, or another supported external workload identity configured for the platform's actual hosting environment.

Create a Workload Identity Pool and provider in the BYOC identity project. Configure an attribute mapping and attribute condition that only admit the specific BYOC provisioning worker identity. Do not grant the entire pool broad access.

Generate an external-account configuration **without** `--service-account`. BYOC must impersonate the customer target and state service accounts independently:

```bash
gcloud iam workload-identity-pools create-cred-config \
  "projects/${WIF_PROJECT_NUMBER}/locations/global/workloadIdentityPools/${WIF_POOL_ID}/providers/${WIF_PROVIDER_ID}" \
  --aws \
  --output-file=secrets/gcp/application_default_credentials.json
```

The `--aws` option above is only an example for a BYOC worker hosted on AWS with an attached workload role. If the platform is hosted on another runtime, use the corresponding `create-cred-config` credential source option from the Google documentation. The platform hosting identity decision must be made before enabling this in production. Do not pass `--service-account`; BYOC must separately impersonate the target and state identities.

Set the external principal string to the exact WIF subject or principal set derived from your pool's attribute mapping, for example:

```bash
export BYOC_WIF_PRINCIPAL="principalSet://iam.googleapis.com/projects/${WIF_PROJECT_NUMBER}/locations/global/workloadIdentityPools/${WIF_POOL_ID}/attribute.aws_role/${EXACT_PLATFORM_ROLE_ATTRIBUTE}"

gcloud iam service-accounts add-iam-policy-binding "$GCP_TARGET_SERVICE_ACCOUNT" \
  --project "$GCP_TARGET_PROJECT_ID" \
  --member "$BYOC_WIF_PRINCIPAL" \
  --role roles/iam.workloadIdentityUser

gcloud iam service-accounts add-iam-policy-binding "$GCP_STATE_SERVICE_ACCOUNT" \
  --project "$GCP_STATE_PROJECT_ID" \
  --member "$BYOC_WIF_PRINCIPAL" \
  --role roles/iam.workloadIdentityUser
```

`EXACT_PLATFORM_ROLE_ATTRIBUTE` must match the attribute mapping you actually configure; do not copy a placeholder literally. Scope the provider's attribute condition to the exact platform worker identity. Do not use a wildcard subject or grant all members of the pool.

For local ADC only, the logged-in developer identity needs `roles/iam.serviceAccountTokenCreator` on both service accounts. Use an isolated sandbox user and never a broad owner account:

```bash
export LOCAL_GCP_USER="$(gcloud config get account)"
gcloud iam service-accounts add-iam-policy-binding "$GCP_TARGET_SERVICE_ACCOUNT" --project "$GCP_TARGET_PROJECT_ID" --member="user:${LOCAL_GCP_USER}" --role=roles/iam.serviceAccountTokenCreator
gcloud iam service-accounts add-iam-policy-binding "$GCP_STATE_SERVICE_ACCOUNT" --project "$GCP_STATE_PROJECT_ID" --member="user:${LOCAL_GCP_USER}" --role=roles/iam.serviceAccountTokenCreator
```

Mount the external-account JSON read-only at `/run/gcp/application_default_credentials.json`. It contains federation configuration rather than a service-account private key, but should still be treated as controlled deployment configuration. Confirm the runtime identity can obtain tokens and impersonate both customer service accounts before enabling the provider.

Production `.env` settings:

```dotenv
PROVISIONING_GCP_ENABLED=true
GCP_AUTH_MODE=workload_identity
GOOGLE_APPLICATION_CREDENTIALS=/run/gcp/application_default_credentials.json
```

The API checks provider enablement and required configuration. The worker reads and validates the mounted credential configuration at startup. ADC user credentials and service-account key JSON are not accepted in production.

## 7. Register and verify a GCP target

Open the BYOC Provisioning Console and register:

- Provider: Google Cloud
- Project ID: `GCP_TARGET_PROJECT_ID`
- Region: for example `asia-south1`
- Target service account: `GCP_TARGET_SERVICE_ACCOUNT`
- GCS state bucket: `GCP_STATE_BUCKET`
- State project ID: `GCP_STATE_PROJECT_ID`
- State service account: `GCP_STATE_SERVICE_ACCOUNT`
- State prefix: a customer/target-specific prefix such as `byoc/provisioning`

The API enforces that the target service account email belongs to the target project and the state service account email belongs to the state project. The two identities must be different.

Click **Verify access**. The worker impersonates both accounts, confirms the target project is active, checks required APIs, confirms the state project is active, confirms bucket ownership and security posture, and exercises the state's list permission. Only then does the target become verified.

## 8. Create and apply a first sandbox stack

The initial templates are:

| Template | Purpose | Input |
|---|---|---|
| `secure_gcp_storage_bucket` | Versioned private GCS bucket with uniform bucket-level access and Public Access Prevention | `bucket_name` beginning `byoc-` |
| `gcp_artifact_registry` | Docker Artifact Registry repository with immutable tags | `repository_id` beginning `byoc-` |

The worker only permits create/no-op plans in v0.16.0. Updates, replacements and deletions are rejected. Review the exact plan SHA-256, approve it as an organization owner/admin, and explicitly apply. The worker then verifies the resource security settings before marking the stack deployed.

The release does not yet deploy an application to Cloud Run or GKE, manage private service endpoints/DNS, import existing GCP resources, support arbitrary HCL, or support update/destroy. Those require additional provider/runtime implementations and live sandbox tests.

## 9. Troubleshooting

- `GCP_CREDENTIALS_UNAVAILABLE`: ensure the config file is mounted into the worker at `GOOGLE_APPLICATION_CREDENTIALS` and readable by the container user.
- `GCP_WIF_CONFIG_REQUIRED`: production WIF must use a valid `external_account` config, not `authorized_user`.
- `GCP_DOUBLE_IMPERSONATION_CONFIG`: remove `service_account_impersonation_url`; BYOC impersonates target and state separately.
- `GCP_SERVICE_ACCOUNT_IMPERSONATION_FAILED`: check IAM Credentials API, `roles/iam.workloadIdentityUser` (WIF) or `roles/iam.serviceAccountTokenCreator` (local ADC) on both service accounts.
- `GCP_STATE_BUCKET_PROJECT_MISMATCH`: the bucket is not owned by the registered state project; correct the target registration or choose a bucket in that project.
- `GCP_STATE_VERSIONING_REQUIRED`, `GCP_STATE_UNIFORM_ACCESS_REQUIRED`, `GCP_STATE_PUBLIC_ACCESS_REQUIRED`: correct the bucket's security posture before retrying target verification.
- `GCP_STATE_ACCESS_DENIED`: the state identity lacks the custom role on the state bucket or project metadata read permission.
- `GCP_REQUIRED_API_DISABLED`: enable Storage, Artifact Registry or Cloud Resource Manager APIs as required in the target project.

Never blindly retry an apply that reached the cloud API and returned an uncertain result. Inspect actual GCP resources and GCS state first; the worker intentionally moves uncertain apply outcomes to reconciliation-required state.
