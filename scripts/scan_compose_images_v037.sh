#!/usr/bin/env bash
set -Eeuo pipefail

# The Trivy binary version and archive digest are intentionally pinned. Update both
# only through a reviewed dependency change, never by downloading an unverified latest.
TRIVY_VERSION="0.77.0"
TRIVY_SHA256="c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6"
OUTPUT_DIR="${BYOC_SECURITY_REPORT_DIR:-artifacts/security}"

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
  echo "This pinned Trivy archive is for Linux x86_64; use the supported CI runner or provide a reviewed architecture-specific build." >&2
  exit 2
fi

command -v docker >/dev/null 2>&1 || { echo "docker is required" >&2; exit 2; }
command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 2; }
command -v sha256sum >/dev/null 2>&1 || { echo "sha256sum is required" >&2; exit 2; }
docker compose version >/dev/null

mkdir -p "$OUTPUT_DIR"
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
archive="$work_dir/trivy.tar.gz"
curl --fail --silent --show-error --location \
  "https://github.com/aquasecurity/trivy/releases/download/v${TRIVY_VERSION}/trivy_${TRIVY_VERSION}_Linux-64bit.tar.gz" \
  --output "$archive"
printf '%s  %s\n' "$TRIVY_SHA256" "$archive" | sha256sum --check --status || {
  echo "Trivy archive SHA-256 verification failed" >&2
  exit 1
}
tar -xzf "$archive" -C "$work_dir" trivy
trivy="$work_dir/trivy"
"$trivy" --version

# Scan all images referenced by the production Compose stack. `pull` obtains only
# upstream images; `build` rebuilds local service images from their Dockerfiles.
# Avoid pulling images for services that are built from this checkout.
# Pull only non-buildable upstream services, then build every local image.
docker compose pull --ignore-buildable
docker compose build --parallel
mapfile -t images < <(docker compose config --images | sed '/^[[:space:]]*$/d' | sort -u)
(( ${#images[@]} > 0 )) || { echo "No Compose images were found to scan" >&2; exit 1; }

scan_failures=0
for image in "${images[@]}"; do
  slug="$(printf '%s' "$image" | sed 's/[^A-Za-z0-9_.-]/_/g')"
  image_id="$(docker image inspect --format '{{.Id}}' "$image")"
  if [[ ! "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "Could not resolve an immutable local image ID for $image" >&2
    scan_failures=1
    continue
  fi
  echo "Scanning image: $image ($image_id)"
  if ! "$trivy" image \
    --exit-code 1 \
    --severity HIGH,CRITICAL \
    --scanners vuln \
    --format json \
    --output "$OUTPUT_DIR/${slug}.trivy.json" \
    "$image_id"; then
    scan_failures=1
  fi
  if ! "$trivy" image \
    --scanners vuln \
    --format cyclonedx \
    --output "$OUTPUT_DIR/${slug}.cdx.json" \
    "$image_id"; then
    scan_failures=1
  fi
done

if (( scan_failures != 0 )); then
  echo "One or more Compose images failed vulnerability scanning or SBOM generation." >&2
  exit 1
fi

echo "All Compose images passed the configured High/Critical vulnerability gate; CycloneDX SBOMs are in $OUTPUT_DIR."
