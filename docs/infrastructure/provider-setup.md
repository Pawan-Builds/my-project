# Provider setup for Infrastructure Identify (v0.7)

This release is **read-only Identify**. The service discovers resource metadata and stores an inventory snapshot. It does not create, modify, import, tag, stop, start, or delete customer resources. Adapt and Build are separate future workflows.

## Common rules

- Use a dedicated BYOC platform worker identity; do not use a developer's personal cloud credentials in production.
- Grant only the read permissions listed below. Do not upload customer access keys, service-principal passwords, or service-account private keys.
- Discovery is scoped to the customer-selected account, subscription, or project.
- The platform caps regions and resource counts. A capped scan is not proof that the entire account was enumerated.
- A resource not seen in a later scan is **not** marked deleted. This avoids false drift when provider permissions are partial or APIs return truncated results.
- Revoke the provider-side trust/delegation as well as the connection in BYOC when access should stop.

## AWS account discovery

### 1. Configure the platform principal

Create a dedicated IAM role for the Infrastructure Discovery worker in the platform's AWS account. Set `AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN` to that exact role ARN in the platform environment. Restrict the worker role's `sts:AssumeRole` permission to the approved BYOC customer role naming convention and approved customer accounts. Do not attach broad administrator permissions.

The API refuses to register an AWS connection when the platform principal ARN is not configured.

### 2. Create a read-only role in the customer account

When the customer adds an AWS connection, BYOC creates a unique ExternalId and displays it once. Create a customer-side role whose trust policy names the platform principal and requires that ExternalId. Example trust policy template (replace the principal and ExternalId with the values displayed for that connection):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": { "AWS": "arn:aws:iam::111122223333:role/ByocDiscoveryWorker" },
      "Action": "sts:AssumeRole",
      "Condition": {
        "StringEquals": {
          "sts:ExternalId": "REPLACE_WITH_CONNECTION_EXTERNAL_ID"
        }
      }
    }
  ]
}
```

Attach a customer-managed read-only policy to the role. The current inventory adapter uses these actions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "ec2:DescribeInstances",
        "ec2:DescribeVpcs",
        "ec2:DescribeSubnets",
        "ec2:DescribeSecurityGroups",
        "rds:DescribeDBInstances",
        "eks:ListClusters",
        "eks:DescribeCluster",
        "ecs:ListClusters",
        "ecs:DescribeClusters",
        "s3:ListAllMyBuckets",
        "s3:GetBucketLocation"
      ],
      "Resource": "*"
    }
  ]
}
```

Review the action list against the exact service catalog you enable. It intentionally has no create/update/delete actions. Some AWS `Describe`/`List` operations require `Resource: "*"`.

### 3. Run discovery

The Infrastructure Center queues a discovery job. The worker uses STS `AssumeRole` with the connection-specific ExternalId and a 15-minute session, then verifies the assumed account ID matches the configured customer account. No customer long-lived access key is stored by BYOC.

If the customer revokes the role trust or the platform connection, future discovery must fail closed.

## Azure subscription discovery

- The platform worker uses its own managed identity or workload identity through `DefaultAzureCredential`.
- Delegate the customer subscription to the platform identity through Azure Lighthouse or an equivalent approved cross-tenant delegation.
- Grant read-only Resource Graph and resource read permissions (normally a `Reader` role at the delegated subscription scope, subject to the customer's governance policy).
- The connection's `tenant_id` is the customer tenant being inventoried. `AZURE_TENANT_ID` in the worker environment, when needed by Workload Identity, is the platform identity's home tenant; do not confuse the two.
- If using workload identity, configure `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, and `AZURE_FEDERATED_TOKEN_FILE` through the platform's secret/configuration system. Never put a client secret in the BYOC connection record.
- The adapter queries Azure Resource Graph with a subscription filter and skip-token pagination. A truncated response without a continuation token is reported as an error rather than silently treated as a complete result.

## Google Cloud project discovery

- Enable the Cloud Asset Inventory API in the project used by the platform identity as required by Google Cloud.
- Grant the platform service identity a least-privilege role containing `cloudasset.assets.searchAllResources` on the customer project. `roles/cloudasset.viewer` is a common starting role; review its permission breadth against the customer's policy.
- Use Application Default Credentials with Workload Identity Federation in production. Do not upload a service-account JSON private key.
- The adapter queries `projects/{project_id}` and caps results at the configured resource limit.

## Existing Kubernetes and on-premises discovery agent

The agent is customer-run and makes outbound HTTPS connections to the BYOC control plane. No inbound management port is required.

Default discovery requests only metadata for:

- Host OS and architecture.
- Docker engine, containers, and Compose projects (when Docker CLI is available).
- Kubernetes nodes, namespaces, deployments, services, StatefulSets, and ingresses (when `kubectl` and a read-only kubeconfig are available).

### Kubernetes permissions

Use a dedicated service account and narrowly-scoped `Role`/`ClusterRole` bindings with `get`/`list` only for the exact resource types being inventoried. Node discovery is cluster-scoped; if the customer does not want cluster-scoped access, omit node discovery and use namespace-scoped permissions. Do not grant `cluster-admin`. Do not grant access to Kubernetes Secrets for the default inventory path.

### Helm is opt-in

Helm's default secret-backed release storage can require listing Kubernetes Secrets. Therefore, Helm release listing is disabled by default. Only set `BYOC_DISCOVERY_INCLUDE_HELM=true` after the customer explicitly approves the additional read scope and RBAC has been reviewed. The default agent does not read Secret contents.

### Docker access

Access to the conventional Docker daemon socket or membership in the `docker` group can confer host-root-equivalent privileges. Prefer a read-only Docker API proxy that exposes only the required GET endpoints. Do not expose an unrestricted Docker socket to the agent.

### Agent credentials

- Create an agent in the organization UI and use the single-use, short-lived enrollment token once.
- Store the returned agent credential in a file with mode `0600` under a directory with mode `0700`.
- Revoke agents that are retired or suspected compromised.
- Do not put enrollment tokens or agent tokens in shell history, command-line arguments, logs, or screenshots. Prefer the agent's token-environment option for enrollment.

The current source agent is a development artifact, not yet a signed, auto-updating production binary. See `PRODUCTION_READINESS.md` before using it beyond a sandbox.
