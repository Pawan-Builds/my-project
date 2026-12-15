#!/usr/bin/env bash
set -euo pipefail
missing=0
for command in git docker python3 node npm; do
  if ! command -v "$command" >/dev/null 2>&1; then
    echo "Missing: $command"
    missing=1
  else
    printf 'Found %-8s %s\n' "$command" "$(command -v "$command")"
  fi
done
if command -v docker >/dev/null 2>&1; then
  docker compose version || { echo "Docker Compose plugin is required"; missing=1; }
fi
if command -v python3 >/dev/null 2>&1; then
  python3 --version
fi
if command -v node >/dev/null 2>&1; then
  node --version
fi
if [[ "$missing" -ne 0 ]]; then
  exit 1
fi
