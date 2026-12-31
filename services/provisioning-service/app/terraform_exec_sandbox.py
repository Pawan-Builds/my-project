#!/usr/bin/env python3
"""Linux pre-exec wrapper for Terraform and its provider-plugin child processes.

This applies process-level defense in depth inside the already constrained worker
container. It is not a container, VM, network, or hostile-code isolation boundary.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import resource
import sys
import select
import signal
import subprocess
import time


def _set_limit(resource_id: int, requested: int, *, hard_margin: int = 0) -> None:
    if requested <= 0:
        raise ValueError("resource limits must be positive")
    current_soft, current_hard = resource.getrlimit(resource_id)
    max_allowed = current_hard
    if max_allowed == resource.RLIM_INFINITY:
        soft_limit = requested
        hard_limit = requested + hard_margin
    else:
        soft_limit = min(requested, max_allowed)
        hard_limit = min(requested + hard_margin, max_allowed)
    if soft_limit <= 0 or hard_limit < soft_limit:
        raise ValueError("inherited resource limit is too restrictive")
    resource.setrlimit(resource_id, (soft_limit, hard_limit))


def apply_process_controls(*, cpu_seconds: int, file_size_bytes: int, nofile: int, nproc: int) -> None:
    """Apply controls before exec so every Terraform provider child inherits them."""
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Terraform process controls require Linux")
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    _set_limit(resource.RLIMIT_CPU, cpu_seconds, hard_margin=2)
    _set_limit(resource.RLIMIT_FSIZE, file_size_bytes)
    _set_limit(resource.RLIMIT_NOFILE, nofile)
    if hasattr(resource, "RLIMIT_NPROC"):
        _set_limit(resource.RLIMIT_NPROC, nproc)

    # PR_SET_NO_NEW_PRIVS prevents exec'd tools and provider plugins from gaining
    # privileges through setuid/setgid binaries or file capabilities.
    libc = ctypes.CDLL(None, use_errno=True)
    prctl = libc.prctl
    prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    prctl.restype = ctypes.c_int
    if prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        error_number = ctypes.get_errno()
        raise OSError(error_number, os.strerror(error_number))


def _arguments(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cpu-seconds", type=int, required=True)
    parser.add_argument("--file-size-bytes", type=int, required=True)
    parser.add_argument("--nofile", type=int, required=True)
    parser.add_argument("--nproc", type=int, required=True)
    parser.add_argument("--cwd")
    parser.add_argument("--output-file")
    parser.add_argument("--output-max-bytes", type=int)
    parser.add_argument("--wall-seconds", type=int)
    options, remainder = parser.parse_known_args(argv)
    if remainder and remainder[0] == "--":
        remainder = remainder[1:]
    if not remainder or not os.path.isabs(remainder[0]):
        raise ValueError("an absolute Terraform executable path is required")
    return options, remainder



def _run_bounded(command: list[str], output_fd: int, output_limit: int, wall_seconds: int) -> int:
    """Supervise Terraform while writing only bounded output to the shared PVC."""
    process = subprocess.Popen(
        command, cwd=os.getcwd(), env=os.environ.copy(),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True, close_fds=True,
    )
    assert process.stdout is not None
    deadline = time.monotonic() + wall_seconds
    total = 0
    stream = process.stdout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            return 124
        ready, _, _ = select.select([stream], [], [], min(0.1, remaining))
        if ready:
            chunk = os.read(stream.fileno(), 65536)
            if not chunk:
                break
            allowed = max(0, output_limit - total)
            if allowed:
                view = memoryview(chunk)[:allowed]
                while view:
                    written = os.write(output_fd, view)
                    view = view[written:]
            total += len(chunk)
            if total > output_limit:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                return 125
        elif process.poll() is not None:
            # Drain any bytes left in the pipe after process exit.
            continue
    return int(process.wait())

def main(argv: list[str] | None = None) -> int:
    try:
        options, command = _arguments(list(sys.argv[1:] if argv is None else argv))
        apply_process_controls(
            cpu_seconds=options.cpu_seconds,
            file_size_bytes=options.file_size_bytes,
            nofile=options.nofile,
            nproc=options.nproc,
        )
        if options.output_file:
            if not options.cwd or not os.path.isabs(options.cwd) or not os.path.isabs(options.output_file):
                raise ValueError("isolated output mode requires absolute workspace and output paths")
            if not options.output_max_bytes or options.output_max_bytes < 65536 or not options.wall_seconds or options.wall_seconds < 1:
                raise ValueError("isolated output mode requires positive bounded output and wall-time limits")
            os.chdir(options.cwd)
            output_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            output_flags |= getattr(os, "O_NOFOLLOW", 0)
            output_fd = os.open(options.output_file, output_flags, 0o600)
            try:
                return _run_bounded(command, output_fd, options.output_max_bytes, options.wall_seconds)
            finally:
                os.close(output_fd)
        os.execve(command[0], command, os.environ)
    except Exception as exc:  # fail closed before Terraform receives cloud credentials
        message = f"Terraform process sandbox setup failed: {type(exc).__name__}\n"
        try:
            os.write(2, message.encode("ascii", errors="replace"))
        except OSError:
            pass
        return 126
    return 126


if __name__ == "__main__":
    raise SystemExit(main())
