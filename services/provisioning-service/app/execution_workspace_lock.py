"""Advisory workspace locks shared by the worker and workspace janitor.

The lock directory is a sibling of customer workspaces on the shared PVC. The
Terraform pod mounts only its workspace subPath, so provider processes cannot
remove or replace the lock that protects janitor cleanup.
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import stat
from pathlib import Path


class WorkspaceBusy(RuntimeError):
    """Raised when another execution or janitor currently owns a workspace."""


def workspace_lock_path(root: str | Path, workspace: str | Path) -> Path:
    root_real = Path(root).resolve(strict=True)
    workspace_real = workspace.resolve(strict=True)
    if root_real == workspace_real or root_real not in workspace_real.parents:
        raise RuntimeError("workspace lock target must be a child of the shared root")
    relative = workspace_real.relative_to(root_real).as_posix()
    if not relative.startswith("byoc-job-") or "/" in relative:
        raise RuntimeError("workspace lock target must be a direct byoc-job-* child")
    lock_dir = root_real / ".byoc-locks"
    try:
        lock_dir.mkdir(mode=0o700, exist_ok=True)
        metadata = lock_dir.lstat()
    except OSError as exc:
        raise RuntimeError("workspace lock directory is unavailable") from exc
    if (stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode)
            or metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
        raise RuntimeError("workspace lock directory must be private and owned by the worker UID")
    return lock_dir / (hashlib.sha256(relative.encode("utf-8")).hexdigest() + ".lock")


def acquire_workspace_lock(root: str | Path, workspace: str | Path, *, blocking: bool = True) -> int:
    """Return an open, exclusively locked file descriptor for a workspace."""
    lock_path = workspace_lock_path(root, workspace)
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(lock_path, flags, 0o600)
        metadata = os.fstat(fd)
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.geteuid()
                or metadata.st_mode & 0o077):
            raise RuntimeError("workspace lock file has unsafe ownership or permissions")
        operation = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        fcntl.flock(fd, operation)
        return fd
    except BlockingIOError as exc:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise WorkspaceBusy("workspace is currently active") from exc
    except Exception:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise


def release_workspace_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
