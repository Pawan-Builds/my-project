"""Remove abandoned Terraform workspaces without racing active executions."""
from __future__ import annotations

import os
import shutil
import stat
import time
from pathlib import Path

from app.execution_workspace_lock import WorkspaceBusy, acquire_workspace_lock, release_workspace_lock, workspace_lock_path


def cleanup_expired_workspaces(root: str | Path, retention_seconds: int, *, now: float | None = None) -> int:
    if retention_seconds < 7200:
        raise ValueError("workspace retention must be at least two hours")
    root_path = Path(root)
    try:
        root_metadata = root_path.lstat()
        resolved_root = root_path.resolve(strict=True)
    except OSError as exc:
        raise RuntimeError("execution workspace root is unavailable") from exc
    if (stat.S_ISLNK(root_metadata.st_mode) or not stat.S_ISDIR(root_metadata.st_mode)
            or root_metadata.st_uid != os.geteuid() or root_metadata.st_mode & 0o077):
        raise RuntimeError("execution workspace root must be a non-symlink directory owned by the janitor UID")
    current_time = time.time() if now is None else float(now)
    removed = 0
    for candidate in resolved_root.iterdir():
        try:
            metadata = candidate.lstat()
            if not candidate.name.startswith("byoc-job-"):
                continue
            if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                continue
            if metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077:
                continue
            resolved = candidate.resolve(strict=True)
            if resolved.parent != resolved_root or current_time - metadata.st_mtime < retention_seconds:
                continue
            try:
                lock_fd = acquire_workspace_lock(resolved_root, candidate, blocking=False)
            except WorkspaceBusy:
                continue
            try:
                # Recheck age after acquiring the lock. The runner touches the
                # workspace before job creation and while polling the Kubernetes Job.
                current_metadata = candidate.lstat()
                if (stat.S_ISLNK(current_metadata.st_mode) or not stat.S_ISDIR(current_metadata.st_mode)
                        or current_metadata.st_uid != os.geteuid()
                        or current_time - current_metadata.st_mtime < retention_seconds):
                    continue
                lock_path = workspace_lock_path(resolved_root, candidate)
                shutil.rmtree(candidate)
                lock_path.unlink(missing_ok=True)
                removed += 1
            finally:
                release_workspace_lock(lock_fd)
        except FileNotFoundError:
            continue
    return removed


def main() -> int:
    root = os.getenv("PROVISIONING_WORK_ROOT", "/var/lib/byoc-execution")
    retention = int(os.getenv("PROVISIONING_EXECUTION_WORKSPACE_RETENTION_SECONDS", "21600"))
    count = cleanup_expired_workspaces(root, retention)
    print(f"Removed {count} abandoned BYOC Terraform workspace(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
