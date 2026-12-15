from __future__ import annotations

import tarfile
from pathlib import Path, PurePosixPath


class UnsafeArchiveError(RuntimeError):
    pass


def extract_github_tarball(
    archive_path: Path,
    destination: Path,
    *,
    max_files: int = 15000,
    max_expanded_bytes: int = 500 * 1024 * 1024,
) -> tuple[int, int]:
    """Extract only regular files/directories, strip GitHub's top-level directory and reject links."""
    destination.mkdir(parents=True, exist_ok=True)
    file_count = 0
    expanded = 0
    try:
        archive = tarfile.open(archive_path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise UnsafeArchiveError("GitHub returned an invalid source archive") from exc

    with archive:
        members = archive.getmembers()
        if len(members) > max_files + 1:
            raise UnsafeArchiveError("Repository contains too many files")
        top_level: str | None = None
        for member in members:
            raw = member.name.replace("\\", "/")
            path = PurePosixPath(raw)
            if path.is_absolute() or any(part in {"..", ""} for part in path.parts):
                raise UnsafeArchiveError("Archive contains an unsafe path")
            if top_level is None:
                top_level = path.parts[0] if path.parts else None
            if not path.parts or path.parts[0] != top_level:
                raise UnsafeArchiveError("Archive contains unexpected top-level paths")
            relative_parts = path.parts[1:]
            if not relative_parts:
                continue
            if member.issym() or member.islnk() or member.isdev() or member.isfifo():
                raise UnsafeArchiveError("Archive contains links or special files which are not permitted")
            if not (member.isdir() or member.isfile()):
                raise UnsafeArchiveError("Archive contains an unsupported file type")
            target = destination.joinpath(*relative_parts)
            resolved = target.resolve()
            root = destination.resolve()
            if root not in resolved.parents and resolved != root:
                raise UnsafeArchiveError("Archive extraction escaped the workspace")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            file_count += 1
            expanded += int(member.size)
            if file_count > max_files or expanded > max_expanded_bytes:
                raise UnsafeArchiveError("Repository archive exceeds extraction limits")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise UnsafeArchiveError("Archive file could not be read")
            remaining = int(member.size)
            with source, target.open("xb") as output:
                while remaining > 0:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise UnsafeArchiveError("Archive file ended unexpectedly")
                    output.write(chunk)
                    remaining -= len(chunk)
            target.chmod(0o600 if member.mode & 0o111 == 0 else 0o700)
    return file_count, expanded
