# Existing infrastructure: Identify / Adapt / Build

These are three separate customer workflows and should appear as separate top-level choices in the dashboard.

## 1. Identify existing (read-only)

Goal: tell a customer what they already run without changing it.

Initial targets:

- AWS/Azure/GCP resources discoverable with provider read-only roles.
- Existing managed Kubernetes clusters (EKS/AKS/GKE and other supported distributions).
- Self-managed and on-premises Kubernetes clusters via a customer-installed connector with restricted Kubernetes RBAC.
- Docker and Docker Compose hosts via a customer-installed, signed, outbound-only connector or another explicit supported connection method.
- VMs and supported cloud resources through provider APIs.

Outputs:

- Inventory and ownership map.
- Runtime and version information where available.
- Public/private exposure and network relationships.
- Tags/labels, region and environment hints.
- Security and configuration observations.
- Estimated cost data only when billing APIs/exports authorize it; label missing coverage.
- Confidence/provenance for each observation.

Security: read-only access by default. Do not ask for a cloud root key, cluster-admin, SSH password or general-purpose remote shell. Use scoped IAM/RBAC, short-lived credentials, revocation, connector signing and an audit record.

## 2. Adapt existing (progressive adoption)

Goal: gradually bring selected existing resources under supported management without forcing a rebuild.

Workflow:

1. Choose a discovered project/resource group/cluster/host.
2. Assess which resource types are supported for import/adoption.
3. Map the current resource to a versioned template/module and identify fields that cannot be represented.
4. Generate an adoption assessment and a read-only diff.
5. Identify drift, ownership ambiguity, hidden dependencies and destructive replacement risk.
6. Create a protected state/import operation in a sandbox or isolated workspace.
7. Review the resulting plan; display imported, unchanged, changed and at-risk resources.
8. Require explicit approval before any update/apply. Import itself must be scoped and recoverable.
9. Record the management boundary and continue in observation-only mode until the customer opts into updates.

Important: Terraform import does not automatically produce a complete desired configuration. Resource import support differs by provider/resource. Do not claim that all discovered infrastructure can be adopted. Support only tested resource types and preserve an exit path.

## 3. Build new

Goal: provision new infrastructure from a versioned, validated catalogue template. It follows architecture design → cost assumptions → source generation → plan → policy checks → customer approval → apply → verification.

No infrastructure changes occur during Identify. Adapt does not silently turn into Build. Build must show every new resource and cost assumption.

## Connector architecture

- A cloud provider adapter performs direct provider API operations using delegated identities.
- A cluster connector runs in the customer environment and initiates outbound connections to a broker. Do not require the customer's Kubernetes API to be publicly exposed.
- A host connector is a separate signed agent with a restricted allowlist of operations, no arbitrary shell tool in normal mode, resource limits and self-update/rollback controls.
- Each connector is scoped to one tenant/project/environment and can be revoked independently.
