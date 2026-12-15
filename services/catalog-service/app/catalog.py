"""Public, customer-neutral architecture catalogue with explicit capability scope.

The catalogue is descriptive only: it never returns customer-specific plans,
credentials, state, or execution artifacts. `reference` means a design pattern;
`limited` means a constrained workflow exists and is described by capability_note.
"""

from copy import deepcopy
from typing import Final

CATALOG_VERSION: Final[str] = "2026.12.1"
_ALLOWED_CATEGORIES: Final[frozenset[str]] = frozenset({"build", "identify", "adapt"})
_ALLOWED_MATURITY: Final[frozenset[str]] = frozenset({"reference", "limited"})

CATALOG: list[dict] = [
    {
        "id": "build-docker-vm",
        "name": "Docker on a virtual machine",
        "category": "build",
        "family": "docker-vm",
        "summary": "Run one or more containerized services on a customer-owned VM.",
        "runtime": "docker",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "reference",
        "capability_note": (
            "Reference architecture only. Actual provisioning is limited to the provider and resource templates "
            "exposed by the configured provisioning service; this entry is not a guarantee that every listed "
            "provider or region is deployable."
        ),
        "best_for": ["small services", "simple hosting", "teams comfortable managing a VM"],
        "tradeoffs": [
            "Customer is responsible for host patching and container operations.",
            "High availability requires additional design.",
        ],
        "requires": ["VM", "networking", "firewall rules", "container runtime"],
    },
    {
        "id": "build-compose-single-host",
        "name": "Docker Compose on a VM",
        "category": "build",
        "family": "docker-compose",
        "summary": "Run a multi-container application on one host using Compose.",
        "runtime": "compose",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "reference",
        "capability_note": (
            "Reference architecture only. BYOC does not operate the customer's host; production availability, "
            "persistent storage, backups and host patching remain customer responsibilities."
        ),
        "best_for": ["MVPs", "internal tools", "small production workloads"],
        "tradeoffs": [
            "Single-host failure is a major availability risk unless mitigated.",
            "Not a cluster scheduler.",
        ],
        "requires": ["VM", "Docker Engine", "Compose plugin", "persistent storage plan"],
    },
    {
        "id": "build-managed-containers",
        "name": "Cloud-managed containers",
        "category": "build",
        "family": "managed-containers",
        "summary": "Deploy containers to a provider-managed runtime without operating Kubernetes directly.",
        "runtime": "managed-containers",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "reference",
        "capability_note": (
            "Reference architecture only. Provider runtime provisioning and application rollout are available "
            "only where a separately documented provider template and customer deployment target exist."
        ),
        "best_for": ["production APIs", "small and medium SaaS", "teams preferring managed operations"],
        "tradeoffs": [
            "Provider-specific configuration and service limits apply.",
            "Portability requires deliberate design.",
        ],
        "requires": ["container image", "runtime service", "networking", "secrets"],
    },
    {
        "id": "build-kubernetes-helm",
        "name": "Managed Kubernetes with Helm",
        "category": "build",
        "family": "kubernetes-helm",
        "summary": "Provision or connect a Kubernetes cluster and deploy versioned Helm releases.",
        "runtime": "kubernetes",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "reference",
        "capability_note": (
            "Reference architecture only. The current customer-side Kubernetes workflow is read-only inventory; "
            "this catalogue item does not provide a managed Kubernetes control plane or Helm release execution."
        ),
        "best_for": ["multi-service applications", "platform teams", "advanced orchestration needs"],
        "tradeoffs": [
            "Higher platform and operational complexity.",
            "Cluster, network, storage and upgrade costs must be modelled.",
        ],
        "requires": ["Kubernetes cluster", "node pools", "networking", "ingress", "storage classes", "Helm"],
    },
    {
        "id": "identify-existing-kubernetes",
        "name": "Identify an existing Kubernetes cluster",
        "category": "identify",
        "family": "existing-kubernetes",
        "summary": "Read-only discovery of an existing managed, self-managed or on-premises cluster.",
        "runtime": "kubernetes",
        "providers": ["aws", "azure", "gcp", "on-prem"],
        "maturity": "limited",
        "capability_note": (
            "Limited to supported customer-side discovery agents, available inventory fields and the "
            "read-only permissions granted by the customer; discovery does not authorize cluster changes."
        ),
        "best_for": ["cluster inventory", "security posture review", "adoption assessment"],
        "tradeoffs": ["Read-only access first; discovery does not imply management authority."],
        "requires": ["customer-approved read-only identity or scoped connector agent"],
    },
    {
        "id": "identify-existing-compose",
        "name": "Identify Docker / Compose hosts",
        "category": "identify",
        "family": "existing-compose-host",
        "summary": "Discover Docker hosts and Compose projects through an explicitly installed, restricted connector.",
        "runtime": "compose",
        "providers": ["aws", "azure", "gcp", "on-prem"],
        "maturity": "limited",
        "capability_note": (
            "Limited to hosts reachable by a customer-installed connector with restricted outbound access and "
            "the host inventory permissions explicitly granted by the customer."
        ),
        "best_for": ["existing VM fleets", "Compose applications", "migration assessment"],
        "tradeoffs": ["Requires a customer-installed agent or another explicitly authorized connection method."],
        "requires": ["restricted outbound connector", "host inventory permission"],
    },
    {
        "id": "identify-existing-vms",
        "name": "Identify existing VMs and cloud resources",
        "category": "identify",
        "family": "existing-cloud-inventory",
        "summary": "Read-only inventory of supported VMs, networking, databases, storage and registries.",
        "runtime": "mixed",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "limited",
        "capability_note": (
            "Limited to resource types implemented by the selected cloud connector and visible to its "
            "read-only IAM or RBAC identity; missing permissions can produce incomplete inventory."
        ),
        "best_for": ["cloud inventory", "cost allocation", "adoption planning"],
        "tradeoffs": ["Inventory completeness depends on permissions and provider APIs."],
        "requires": ["read-only cloud role", "resource discovery APIs"],
    },
    {
        "id": "adapt-existing-resources",
        "name": "Adapt selected existing resources",
        "category": "adapt",
        "family": "existing-resource-adoption",
        "summary": "Assess, map and selectively import supported resources into managed workflows.",
        "runtime": "mixed",
        "providers": ["aws", "azure", "gcp"],
        "maturity": "limited",
        "capability_note": (
            "Limited to AWS resource types explicitly exposed by the adoption API. Azure and GCP import "
            "execution, automatic state mutation and unreviewed resource changes are not provided."
        ),
        "best_for": ["gradual adoption", "drift baselining", "migration without rebuild"],
        "tradeoffs": ["Import support is resource-specific; ownership and state must be reconciled before changes."],
        "requires": ["discovery snapshot", "adoption plan", "state import support", "explicit approval"],
    },
]


def _validate_catalog() -> None:
    """Fail fast on public catalogue metadata that could overstate product scope."""
    seen_ids: set[str] = set()
    for item in CATALOG:
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id.strip() or item_id in seen_ids:
            raise RuntimeError("Catalogue item IDs must be non-empty and unique")
        seen_ids.add(item_id)
        if item.get("category") not in _ALLOWED_CATEGORIES:
            raise RuntimeError(f"Invalid catalogue category for {item_id}")
        if item.get("maturity") not in _ALLOWED_MATURITY:
            raise RuntimeError(f"Invalid catalogue maturity for {item_id}")
        note = item.get("capability_note")
        if not isinstance(note, str) or not note.strip() or "planned" in note.lower():
            raise RuntimeError(f"Catalogue item {item_id} needs an accurate capability_note")


_validate_catalog()


def list_catalog(category: str | None = None) -> list[dict]:
    """Return defensive copies so callers cannot mutate the process-wide catalogue."""
    if category is None or category == "all":
        items = CATALOG
    elif category not in _ALLOWED_CATEGORIES:
        return []
    else:
        items = [item for item in CATALOG if item["category"] == category]
    return deepcopy(items)


def get_catalog_item(item_id: str) -> dict | None:
    """Return a defensive copy of a public catalogue item."""
    item = next((item for item in CATALOG if item["id"] == item_id), None)
    return deepcopy(item) if item is not None else None
