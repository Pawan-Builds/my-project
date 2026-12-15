from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

from app.config import Settings

LogCallback = Callable[[str, str, str], None]


class BuildExecutionError(RuntimeError):
    pass


def _run_command(
    command: list[str],
    *,
    env: dict[str, str],
    timeout: int,
    log: LogCallback,
    stage: str,
    max_output_bytes: int = 4 * 1024 * 1024,
) -> str:
    """Run a worker command with bounded output and process-group timeout handling."""
    try:
        process = subprocess.Popen(
            command,
            cwd=env.get("BYOC_BUILD_CONTEXT"),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        raise BuildExecutionError(f"Required tool is not installed: {command[0]}") from exc
    except OSError as exc:
        raise BuildExecutionError(f"Could not start required tool: {command[0]}") from exc

    assert process.stdout is not None
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    line_buffer = bytearray()
    captured = bytearray()
    total_bytes = 0
    logged_bytes = 0
    output_truncated = False
    started = time.monotonic()

    def emit_line(raw: bytes) -> None:
        if not raw:
            return
        log("info", stage, raw.decode("utf-8", errors="replace")[:4000])

    try:
        eof = False
        while not eof:
            elapsed = time.monotonic() - started
            if elapsed > timeout:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait(timeout=5)
                raise BuildExecutionError(f"{stage} exceeded its {timeout}-second time limit")

            events = selector.select(timeout=min(0.5, max(0.05, timeout - elapsed)))
            if not events:
                if process.poll() is not None:
                    # The pipe will become readable once all inherited writers close.
                    continue
                continue

            chunk = os.read(process.stdout.fileno(), 8192)
            if not chunk:
                eof = True
                continue

            total_bytes += len(chunk)
            if logged_bytes < max_output_bytes:
                allowed = max_output_bytes - logged_bytes
                accepted = chunk[:allowed]
                captured.extend(accepted)
                logged_bytes += len(accepted)
                line_buffer.extend(accepted)
                while b"\n" in line_buffer:
                    line, _, remainder = line_buffer.partition(b"\n")
                    emit_line(line.rstrip(b"\r"))
                    line_buffer = bytearray(remainder)
                if len(line_buffer) > 8192:
                    emit_line(bytes(line_buffer[:8192]) + " …[line truncated]".encode("utf-8"))
                    line_buffer.clear()
                if len(chunk) > allowed and not output_truncated:
                    output_truncated = True
                    emit_line(b"[additional command output suppressed after the configured log-size limit]")
            elif not output_truncated:
                output_truncated = True
                emit_line(b"[additional command output suppressed after the configured log-size limit]")

        if line_buffer:
            emit_line(bytes(line_buffer))
        return_code = process.wait(timeout=5)
    finally:
        selector.close()
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)
        process.stdout.close()

    if return_code != 0:
        raise BuildExecutionError(f"{stage} failed with exit code {return_code}")
    return captured.decode("utf-8", errors="replace")




def _quarantine_reference(image_ref: str, run_id: str) -> str:
    """Return a quarantine repository alongside the immutable final repository.

    Supports both a single repository segment and nested OCI repository paths.
    """
    if "/" not in image_ref:
        raise BuildExecutionError("Image reference must include a registry host and repository")
    registry, repository_tag = image_ref.split("/", 1)
    if ":" not in repository_tag:
        raise BuildExecutionError("Image reference must include an explicit tag")
    repository, _tag = repository_tag.rsplit(":", 1)
    if not registry or not repository or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", run_id):
        raise BuildExecutionError("Image reference or build run identifier is invalid")
    parts = repository.split("/")
    if any(not part or part in {".", ".."} for part in parts):
        raise BuildExecutionError("Image repository path is invalid")
    quarantine_repository = "/".join([*parts[:-1], "_byoc-quarantine", parts[-1]])
    return f"{registry}/{quarantine_repository}:{run_id[-16:]}"


class BuildKitExecutor:
    """Remote BuildKit client. It never talks to the host Docker socket."""

    def __init__(self, settings: Settings):
        self.settings = settings

    def build_and_scan_with_artifacts(
        self,
        *,
        source_dir: Path,
        dockerfile_path: str,
        context_path: str,
        test_target: str | None,
        image_ref: str,
        registry_username: str,
        registry_password: str,
        run_id: str,
        log: LogCallback,
        provenance_inputs: dict | None = None,
    ) -> tuple[str, str, str, dict]:
        context_dir = (source_dir / context_path).resolve()
        dockerfile = (source_dir / dockerfile_path).resolve()
        source_root = source_dir.resolve()
        if source_root not in context_dir.parents and context_dir != source_root:
            raise BuildExecutionError("Build context escapes the checked-out source directory")
        if source_root not in dockerfile.parents and dockerfile != source_root:
            raise BuildExecutionError("Dockerfile path escapes the checked-out source directory")
        if not context_dir.is_dir():
            raise BuildExecutionError("Configured build context directory does not exist")
        if not dockerfile.is_file():
            raise BuildExecutionError("Configured Dockerfile does not exist")

        with tempfile.TemporaryDirectory(prefix=f"byoc-build-{run_id[:12]}-") as temporary:
            temp_path = Path(temporary)
            docker_config = temp_path / "docker-config"
            docker_config.mkdir(mode=0o700)
            auth = base64.b64encode(f"{registry_username}:{registry_password}".encode()).decode("ascii")
            config = {"auths": {self._registry_key(image_ref): {"username": registry_username, "password": registry_password, "auth": auth}}}
            config_path = docker_config / "config.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            os.chmod(config_path, 0o600)
            metadata_path = temp_path / "build-metadata.json"
            env = os.environ.copy()
            env["DOCKER_CONFIG"] = str(docker_config)
            env["BYOC_BUILD_CONTEXT"] = str(context_dir)

            log("info", "scanning", "Running Trivy source scan (critical and high findings fail the pipeline).")
            trivy_command = [
                self.settings.trivy_bin, "fs", "--scanners", "vuln,misconfig,secret",
                "--severity", "CRITICAL,HIGH", "--ignore-unfixed", "--exit-code", "1",
                "--no-progress", str(source_dir),
            ]
            _run_command(trivy_command, env=env, timeout=300, log=log, stage="scanning")

            buildctl_base = [
                "buildctl", "--addr", self.settings.buildkit_addr,
                "--tlscacert", self.settings.buildkit_ca,
                "--tlscert", self.settings.buildkit_cert,
                "--tlskey", self.settings.buildkit_key,
                "build", "--progress=plain", "--frontend", "dockerfile.v0",
                "--local", f"context={context_dir}",
                "--local", f"dockerfile={dockerfile.parent}",
                "--opt", f"filename={dockerfile.name}",
            ]

            if test_target:
                log("info", "testing", f"Executing Dockerfile test stage '{test_target}' inside the isolated BuildKit worker.")
                test_output = temp_path / "test-stage-output"
                test_output.mkdir(mode=0o700)
                test_command = buildctl_base + [
                    "--opt", f"target={test_target}",
                    "--output", f"type=local,dest={test_output}",
                ]
                _run_command(test_command, env=env, timeout=1200, log=log, stage="testing")
                log("info", "testing", "Dockerfile test stage completed successfully.")
                shutil.rmtree(test_output, ignore_errors=True)

            # Push the first copy to a private quarantine namespace. It is not
            # exposed as the final image until the vulnerability scan passes.
            candidate_ref = _quarantine_reference(image_ref, run_id)
            candidate_metadata = temp_path / "candidate-metadata.json"
            log("info", "building", "Building and pushing a private quarantine image with remote BuildKit.")
            candidate_command = buildctl_base + [
                "--output", f"type=image,name={candidate_ref},push=true",
                "--metadata-file", str(candidate_metadata),
            ]
            _run_command(candidate_command, env=env, timeout=1200, log=log, stage="building")

            log("info", "scanning", "Scanning the quarantine image with Trivy before publishing the final tag.")
            image_scan = [
                self.settings.trivy_bin, "image", "--scanners", "vuln",
                "--severity", "CRITICAL,HIGH", "--ignore-unfixed", "--exit-code", "1",
                "--no-progress", candidate_ref,
            ]
            _run_command(image_scan, env=env, timeout=600, log=log, stage="scanning")

            # Produce a CycloneDX SBOM for the exact quarantined image which passed
            # the vulnerability gate. If SBOM generation fails, do not publish the
            # candidate under the customer-visible final tag.
            sbom_path = temp_path / "image-sbom.cdx.json"
            log("info", "sbom", "Generating CycloneDX SBOM for the scanned image.")
            sbom_command = [
                self.settings.trivy_bin, "image", "--format", "cyclonedx",
                "--output", str(sbom_path), "--scanners", "vuln", "--no-progress", candidate_ref,
            ]
            _run_command(sbom_command, env=env, timeout=600, log=log, stage="sbom")
            try:
                sbom_raw = sbom_path.read_bytes()
                if not sbom_raw or len(sbom_raw) > 5 * 1024 * 1024:
                    raise BuildExecutionError("Generated SBOM is empty or exceeds the 5 MiB storage limit")
                sbom_object = json.loads(sbom_raw)
                if not isinstance(sbom_object, dict) or sbom_object.get("bomFormat") != "CycloneDX":
                    raise BuildExecutionError("Trivy did not produce a valid CycloneDX SBOM")
                sbom_json = json.dumps(sbom_object, sort_keys=True, separators=(",", ":"))
                sbom_sha256 = hashlib.sha256(sbom_json.encode("utf-8")).hexdigest()
            except (OSError, json.JSONDecodeError) as exc:
                raise BuildExecutionError("Could not read the generated CycloneDX SBOM") from exc

            # Obtain the digest of the exact quarantined artifact before promotion.
            # Do not rebuild after scanning: mutable base tags or non-deterministic
            # build steps could otherwise publish an image different from the one
            # that passed the scan. Skopeo copies the already-scanned manifest and
            # --preserve-digests fails closed if the registry cannot preserve it.
            try:
                candidate_metadata_value = json.loads(candidate_metadata.read_text(encoding="utf-8"))
                digest = candidate_metadata_value.get("containerimage.digest")
            except (json.JSONDecodeError, OSError):
                digest = None
            if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise BuildExecutionError("BuildKit did not return a valid quarantine image digest")

            log("info", "publishing", "Image passed vulnerability scanning and SBOM generation. Promoting the exact quarantined manifest without rebuilding.")
            promote_command = [
                "skopeo", "copy", "--all", "--preserve-digests",
                "--src-authfile", str(config_path), "--dest-authfile", str(config_path),
                f"docker://{candidate_ref}", f"docker://{image_ref}",
            ]
            _run_command(promote_command, env=env, timeout=900, log=log, stage="publishing")
            provenance_source = provenance_inputs or {}
            provenance = {
                "schema_version": "byoc.build-provenance.v1",
                "builder": {"name": "BYOC BuildKit Executor", "transport": "remote-mtls-buildkit"},
                "source": {
                    "repository": str(provenance_source.get("repository_full_name", "")),
                    "commit_sha": str(provenance_source.get("commit_sha", "")),
                    "dockerfile_path": dockerfile_path,
                    "context_path": context_path,
                },
                "build": {
                    "pipeline_run_id": run_id,
                    "test_target": test_target,
                    "source_scan": "passed",
                    "image_scan": "passed",
                    "promotion": "registry-manifest-copy-preserve-digests",
                    "scan_severities_blocked": ["CRITICAL", "HIGH"],
                },
                "artifact": {"image_ref": image_ref, "digest": digest},
                "sbom": {"format": "CycloneDX", "sha256": sbom_sha256},
            }
            return digest, image_ref, sbom_json, provenance

    def build_and_scan(self, **kwargs) -> tuple[str, str]:
        """Backward-compatible helper for callers which only need image metadata."""
        digest, image_ref, _sbom, _provenance = self.build_and_scan_with_artifacts(**kwargs)
        return digest, image_ref

    @staticmethod
    def _registry_key(image_ref: str) -> str:
        return image_ref.split("/", 1)[0]
