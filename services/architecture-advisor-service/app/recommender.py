from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.schemas import RecommendationRequest

PROVIDER_RUNTIME_NAMES = {
    "aws": {
        "managed-containers": "Amazon ECS with AWS Fargate",
        "kubernetes": "Amazon EKS",
        "database": "Amazon RDS / Aurora (subject to selected engine and region)",
    },
    "azure": {
        "managed-containers": "Azure Container Apps",
        "kubernetes": "Azure Kubernetes Service (AKS)",
        "database": "Azure Database for PostgreSQL / supported managed database",
    },
    "gcp": {
        "managed-containers": "Google Cloud Run",
        "kubernetes": "Google Kubernetes Engine (GKE)",
        "database": "Cloud SQL / supported managed database",
    },
}


def _runtime_name(provider: str, runtime: str) -> str:
    if runtime == "compose":
        return "Docker Compose on a customer-owned VM"
    if runtime == "docker":
        return "Docker on a customer-owned VM or supported managed host"
    if runtime == "helm":
        return f"{PROVIDER_RUNTIME_NAMES[provider]['kubernetes']} with Helm releases"
    return PROVIDER_RUNTIME_NAMES[provider].get(runtime, runtime)


def recommend(payload: RecommendationRequest) -> dict:
    """Deterministic rules-first recommendation. AI may explain, never bypass validation."""
    provider = payload.cloud_provider
    user_count = payload.expected_monthly_users
    production = payload.environment == "production"
    high_availability = payload.needs_high_availability

    candidates = [
        {
            "id": "simple-compose",
            "runtime": "compose",
            "title": "Simple container stack",
            "fit": "MVP, development or modest workloads",
            "why": ["Low operational overhead", "Easy to understand and export", "Suitable when one-host availability is acceptable"],
            "tradeoffs": ["A single VM is a failure domain", "Scaling and rolling updates require additional design", "Customer must manage host patching"],
            "recommended_for_production": not high_availability and user_count <= 5000,
        },
        {
            "id": "managed-containers",
            "runtime": "managed-containers",
            "title": "Managed container platform",
            "fit": "Most small and growing SaaS applications",
            "why": ["Avoids operating a Kubernetes control plane", "Supports repeatable deployments", "Can scale within provider service limits"],
            "tradeoffs": ["Provider-specific runtime behaviour", "Service quotas and networking differ by cloud", "Cost depends on requests, CPU, memory and traffic"],
            "recommended_for_production": True,
        },
        {
            "id": "kubernetes-helm",
            "runtime": "kubernetes",
            "title": "Kubernetes with Helm",
            "fit": "Complex multi-service systems and teams with Kubernetes capability",
            "why": ["Rich orchestration and ecosystem", "Helm supports reusable application releases", "Suitable for complex platform requirements"],
            "tradeoffs": ["Higher operating and security complexity", "Cluster and node capacity cost money even at low application traffic", "Requires upgrade, networking and storage operations"],
            "recommended_for_production": high_availability or user_count > 5000,
        },
    ]

    # Put a requested architecture first, but retain alternatives so the user can compare.
    if payload.preferred_runtime:
        preference = "kubernetes" if payload.preferred_runtime == "helm" else payload.preferred_runtime
        candidates.sort(key=lambda option: option["runtime"] != preference)
    else:
        # Managed containers is the default middle-ground for new production workloads.
        candidates.sort(key=lambda option: option["id"] != "managed-containers")

    options = []
    for option in candidates:
        runtime = option["runtime"]
        provider_service = _runtime_name(provider, runtime)
        options.append(
            {
                **option,
                "provider": provider,
                "provider_service": provider_service,
                "database_choice": payload.database,
                "environment": payload.environment,
                "region": payload.region,
                "editable": ["runtime", "database", "region", "replicas", "availability", "networking", "backup_policy", "scaling"],
                "cost_estimate": {
                    "status": "pricing_snapshot_required",
                    "message": "Open Architecture Studio and calculate an estimate from a current imported provider/region pricing snapshot. No price is guessed or presented as a quote.",
                    "requires": ["resource sizing", "monthly hours", "storage", "data transfer", "database and backup assumptions", "current price snapshot"],
                },
            }
        )

    return {
        "recommendation_id": str(uuid.uuid4()),
        "catalog_version": "2026.12.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "project_name": payload.project_name,
        "application_summary": payload.application_description,
        "provider": provider,
        "region": payload.region,
        "environment": payload.environment,
        "inputs": payload.model_dump(),
        "options": options,
        "disclaimer": "These are candidate designs, not provisionable plans. Region, quotas, costs, security policies and template support must be validated before generating source or infrastructure plans.",
    }


def customize(payload: dict) -> dict:
    """Validate the editable architecture fields and return a structured draft."""
    runtime = payload["runtime"]
    provider = payload["cloud_provider"]
    if runtime in {"kubernetes", "helm"}:
        deployment = _runtime_name(provider, "helm" if runtime == "helm" else "kubernetes")
        notes = ["Kubernetes cluster lifecycle, node pools, CNI, ingress, CSI, upgrades and backups require explicit template selection."]
    elif runtime == "compose":
        deployment = "Docker Compose on a customer-owned VM"
        notes = ["Compose is single-host by default; production availability needs an explicit recovery and failover design."]
    elif runtime == "docker":
        deployment = "Docker on a customer-owned VM or supported managed host"
        notes = ["Host patching, firewalling, log retention and container restart policy must be defined."]
    else:
        deployment = _runtime_name(provider, "managed-containers")
        notes = ["Provider runtime capabilities and limits must be checked in the selected region."]

    return {
        "architecture_draft_id": str(uuid.uuid4()),
        "status": "validated_draft_only",
        "project_name": payload["project_name"],
        "provider": provider,
        "region": payload["region"],
        "runtime": runtime,
        "deployment_target": deployment,
        "database": payload["database"],
        "environment": payload["environment"],
        "replicas": payload["replicas"],
        "high_availability_requested": payload["needs_high_availability"],
        "validation_notes": notes,
        "next_steps": ["Check provider and region support", "Select an approved, versioned template", "Validate price assumptions", "Run security policies", "Generate source bundle after entitlement verification"],
        "no_cloud_changes_made": True,
    }
