# `.env` audit — BYOC v0.15.0

This audit is based on the `.env` text pasted into the conversation. It does not read the user's actual file on their WSL machine. Secret values are deliberately not repeated here.

## Findings

1. **Duplicate keys:** the pasted file repeats the v0.9/v0.10 provisioning block. Repeated names include `PROVISIONING_PORT`, `NEXT_PUBLIC_PROVISIONING_API`, `PROVISIONING_AUTO_CREATE_SCHEMA`, `PROVISIONING_EXTERNAL_ID_SECRET`, `PROVISIONING_PLAN_ENCRYPTION_KEY`, `PROVISIONING_KMS_KEY_ID`, `PROVISIONING_PLATFORM_PRINCIPAL_ARN`, the provisioning worker timing/retry settings, `ENTITLEMENTS_DEV_ENABLE_INFRASTRUCTURE_PROVISIONING`, `AWS_DEFAULT_REGION`, and `NEXT_PUBLIC_ADVISOR_API`. In a dotenv/Compose parse, the later occurrence generally overrides an earlier one. This means the later weak/local-only ExternalId value and later Fernet key may be the effective values. Keep one canonical block only.
2. **URL formatting:** several values are wrapped in Markdown link syntax and some `:` characters are escaped. `.env` must contain plain URL values, without `[ ]`, `( )`, Markdown links, backslashes, or angle brackets.
3. **Comments:** lines prefixed with `\\#` or `\#` should be ordinary `#` comments.
4. **Azure not configured:** `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and token paths were blank/not configured in the pasted file; there was no `PROVISIONING_AZURE_ENABLED` or `AZURE_AUTH_MODE`. Azure stays disabled until a managing identity, customer Lighthouse delegation, and separate state identity are configured. For local WSL tests, add `PROVISIONING_AZURE_ENABLED=true`, `AZURE_AUTH_MODE=azure_cli`, and `AZURE_TENANT_ID=<BYOC_MANAGING_TENANT_ID>` only after onboarding is ready. Keep `AZURE_CLIENT_ID` empty in CLI mode.
5. **AWS key fields:** the blank `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` fields are correct. Keep them blank and use SSO/workload roles.
6. **GitHub App:** App ID, slug, client values, private key and webhook secret were blank. GitHub App operations are not live until configured. `GITHUB_STATE_ENCRYPTION_KEY` must be a valid Fernet key when GitHub App OAuth is enabled.
7. **Build pipeline:** `PIPELINE_EXECUTOR=mock` means builds are simulated. An empty `BUILDKIT_ADDR` means no live isolated BuildKit builder is configured.
8. **Environment mode:** `APP_ENV=development` and `PROVISIONING_AUTO_CREATE_SCHEMA=true` are local development settings. Production needs managed secret storage/KMS, versioned migrations and schema auto-create disabled.
9. **GCP path:** `GOOGLE_APPLICATION_CREDENTIALS` points at a container path, but the pasted Compose configuration does not by itself prove the credential file is mounted or that GCP discovery is configured.

## Security: values shared in the chat must be rotated

Treat every non-empty secret pasted in the conversation as exposed, including internal service authentication, pipeline/provisioning encryption keys, worker/agent peppers, the pricing-import token, and local administrator/database passwords. Do not copy the exposed values into a new `.env`.

- Generate a new `INTERNAL_SERVICE_KEY` and deploy the same new value to every service that consumes it in one coordinated restart.
- Generate a new `INFRA_WORKER_SERVICE_KEY`. Existing worker enrollments/tokens may need re-enrollment when `INFRA_AGENT_TOKEN_PEPPER` changes.
- Changing `DEPLOYMENT_AGENT_TOKEN_PEPPER` invalidates existing deployment-agent tokens; re-enroll affected agents.
- Changing `PROVISIONING_EXTERNAL_ID_SECRET` invalidates current provisioning worker leases and customer-delivery callback tokens. Wait for no jobs/callbacks to be in flight, then rotate it in both provisioning API and worker together.
- `PROVISIONING_PLAN_ENCRYPTION_KEY` protects stored ExternalId material, saved Terraform plans and delivery callback ciphertexts. **Do not simply replace it.** Stop provisioning API/worker, back up the provisioning database, dry-run and then use `scripts/rotate-provisioning-fernet-key.py --apply` to re-encrypt existing rows. Follow its prompts and use the generated `.next` key.
- `PIPELINE_SECRET_ENCRYPTION_KEY` protects saved registry credentials. Stop pipeline API/worker, back up the pipelines database, then use `scripts/rotate-pipeline-fernet-key.py --apply`.
- `GITHUB_STATE_ENCRYPTION_KEY` protects short-lived OAuth PKCE verifiers. Rotating it expires any in-progress OAuth handshakes; allow existing short-lived flows to expire before restarting with a new key.
- Rotate the pricing-import token directly and update the operator/client using it.
- Change the Postgres role password in PostgreSQL **and** update `.env`; replacing only the `.env` value will break the running database connection. Rotate the local Keycloak admin password in Keycloak as well.

The two Fernet rotators are local-development tools and refuse production/KMS mode. Production key lifecycle belongs in KMS/managed secret storage.

## Generate fresh local values

Run these commands locally; do not paste generated results back into chat or commit them:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"  # run separately for each random secret
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # run separately for each Fernet key
```

Use different random values for `INTERNAL_SERVICE_KEY`, `INFRA_WORKER_SERVICE_KEY`, `INFRA_AGENT_TOKEN_PEPPER`, `DEPLOYMENT_AGENT_TOKEN_PEPPER`, `PROVISIONING_EXTERNAL_ID_SECRET`, and `ARCHITECTURE_PRICING_IMPORT_TOKEN`. Generate independent Fernet keys for `PIPELINE_SECRET_ENCRYPTION_KEY`, `PROVISIONING_PLAN_ENCRYPTION_KEY`, and `GITHUB_STATE_ENCRYPTION_KEY`.

## Canonical environment file

The patch includes `.env.v0.15.template`, containing one clean, deduplicated set of variables, plain URLs, Azure v0.15 settings, and placeholders instead of the pasted secrets. It is a reference, not a ready-to-run file. Merge it into the existing ignored `.env`; generate all secret placeholders locally; then run:

```bash
python scripts/validate-env-v015.py --file .env
```

The validator reports key names and line numbers only; it does not print secret values. It deliberately fails while generated placeholders or unsafe duplicate/URL formatting issues remain.
