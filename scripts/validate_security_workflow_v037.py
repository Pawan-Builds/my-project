#!/usr/bin/env python3
"""Fail closed on unpinned third-party actions or missing supply-chain jobs."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/security-supply-chain.yml"
DEPENDABOT = ROOT / ".github/dependabot.yml"
SHA_REF = re.compile(r"^[0-9a-f]{40}$")
REQUIRED_JOBS = {
    "secret-detection", "filesystem-security", "python-dependencies",
    "dashboard-dependencies", "container-security-and-sbom", "workflow-policy",
}
REQUIRED_PIP_DIRS = {
    "/services/catalog-service", "/services/entitlements-service",
    "/services/organization-service", "/services/architecture-advisor-service",
    "/services/github-integration-service", "/services/pipeline-service",
    "/services/deployment-service", "/services/infrastructure-service",
    "/services/provisioning-service", "/packages/platform-common",
}
REQUIRED_DOCKER_DIRS = {
    "/services/architecture-advisor-service", "/services/catalog-service",
    "/services/deployment-service", "/services/entitlements-service",
    "/services/github-integration-service", "/services/infrastructure-service",
    "/services/organization-service", "/services/pipeline-service",
    "/services/provisioning-service",
}
REQUIRED_TERRAFORM_DIRS = {
    "/infra/acceptance/aws", "/infra/acceptance/azure", "/infra/acceptance/gcp",
    "/infra/aws/production-backup-bucket-v035",
}

def _unpinned_action_references(workflow_text: str) -> list[str]:
    unpinned: list[str] = []
    for match in re.finditer(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", workflow_text, re.MULTILINE):
        reference = match.group(1)
        if reference.startswith("./"):
            continue
        if "@" not in reference or not SHA_REF.fullmatch(reference.rsplit("@", 1)[1]):
            unpinned.append(reference)
    return unpinned


def validate() -> list[str]:
    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(workflow_text)
    if not isinstance(workflow, dict):
        raise ValueError("security workflow must be a YAML mapping")
    jobs = workflow.get("jobs")
    if not isinstance(jobs, dict) or not REQUIRED_JOBS.issubset(jobs):
        raise ValueError("security workflow is missing a required scan job")
    workflow_files = sorted((ROOT / ".github/workflows").glob("*.yml"))
    workflow_files += sorted((ROOT / ".github/workflows").glob("*.yaml"))
    unpinned: list[str] = []
    for workflow_path in workflow_files:
        text = workflow_path.read_text(encoding="utf-8")
        try:
            parsed = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"invalid workflow YAML: {workflow_path.relative_to(ROOT)}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"workflow must be a YAML mapping: {workflow_path.relative_to(ROOT)}")
        unpinned.extend(
            f"{workflow_path.relative_to(ROOT)}: {reference}"
            for reference in _unpinned_action_references(text)
        )
    if unpinned:
        raise ValueError("every third-party action in every workflow must be pinned to a full commit SHA: " + "; ".join(unpinned))
    if "fetch-depth: 0" not in workflow_text:
        raise ValueError("secret detection must fetch full git history")
    for required in ("pip-audit==2.10.1", "npm audit --audit-level=high", "CRITICAL,HIGH", "version: v0.77.0"):
        if required not in workflow_text:
            raise ValueError(f"security workflow is missing required check: {required}")
    if "ignore-unfixed: true" in workflow_text:
        raise ValueError("High/Critical filesystem findings must not be silently ignored when no fix is published")
    image_scanner = (ROOT / "scripts/scan_compose_images_v037.sh").read_text(encoding="utf-8")
    if (
        "--format cyclonedx" not in image_scanner
        or "--exit-code 1" not in image_scanner
        or "docker compose pull --ignore-buildable" not in image_scanner
        or "docker image inspect --format '{{.Id}}'" not in image_scanner
        or "--ignore-unfixed" in image_scanner
    ):
        raise ValueError("Compose image scan must fail on all High/Critical findings and generate SBOMs for immutable image IDs")

    dependabot = yaml.safe_load(DEPENDABOT.read_text(encoding="utf-8"))
    updates = dependabot.get("updates", []) if isinstance(dependabot, dict) else []
    pip_dirs = {
        item.get("directory")
        for item in updates
        if item.get("package-ecosystem") == "pip"
    }
    if not REQUIRED_PIP_DIRS.issubset(pip_dirs):
        raise ValueError("Dependabot must cover every service and platform-common Python dependency directory")
    docker_dirs = {
        item.get("directory")
        for item in updates
        if item.get("package-ecosystem") == "docker"
    }
    if docker_dirs != REQUIRED_DOCKER_DIRS:
        raise ValueError(
            "Dependabot Docker updates must cover every service Dockerfile exactly; "
            f"missing={sorted(REQUIRED_DOCKER_DIRS - docker_dirs)}, "
            f"unexpected={sorted(docker_dirs - REQUIRED_DOCKER_DIRS)}"
        )
    terraform_dirs = {
        item.get("directory")
        for item in updates
        if item.get("package-ecosystem") == "terraform"
    }
    if terraform_dirs != REQUIRED_TERRAFORM_DIRS:
        raise ValueError(
            "Dependabot Terraform updates must cover all managed Terraform roots exactly; "
            f"missing={sorted(REQUIRED_TERRAFORM_DIRS - terraform_dirs)}, "
            f"unexpected={sorted(terraform_dirs - REQUIRED_TERRAFORM_DIRS)}"
        )
    npm_dirs = {
        item.get("directory")
        for item in updates
        if item.get("package-ecosystem") == "npm"
    }
    if npm_dirs != {"/web/dashboard"}:
        raise ValueError("Dependabot npm updates must cover the dashboard lockfile")
    ecosystems = {item.get("package-ecosystem") for item in updates}
    if not {"github-actions", "pip", "npm", "docker", "terraform"}.issubset(ecosystems):
        raise ValueError("Dependabot must cover Actions, Python, npm, Docker and Terraform updates")
    return [
        f"all external actions in {len(workflow_files)} workflows pinned to full commit SHAs",
        "full git history secret scanning configured",
        "Python, npm, filesystem and image scans configured",
        "image scanning generates CycloneDX SBOMs",
        "Dependabot covers all service dependency ecosystems",
    ]


def main() -> int:
    try:
        checks = validate()
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"FAIL security workflow: {exc}", file=sys.stderr)
        return 1
    for check in checks:
        print(f"PASS {check}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
