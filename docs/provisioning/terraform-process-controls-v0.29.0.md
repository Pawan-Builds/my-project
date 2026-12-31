# Terraform process controls — v0.29.0

## Process boundary

The worker starts a small Python pre-exec wrapper, which applies Linux process controls and then replaces itself with the pinned Terraform executable. Because Terraform provider plugins are child processes, the limits and `no_new_privs` setting are inherited by them.

The wrapper sets:

- `PR_SET_NO_NEW_PRIVS`;
- `RLIMIT_CPU` (soft limit with a small hard-limit margin);
- `RLIMIT_FSIZE` (maximum individual file size);
- `RLIMIT_NOFILE` (open file descriptors);
- `RLIMIT_NPROC` (process/thread count for the worker UID);
- `RLIMIT_CORE=0` and `umask=077`.

The existing worker-container memory, CPU and PID cgroup limits remain authoritative for aggregate container resource use. `RLIMIT_AS` is intentionally not used because Terraform and its providers are Go binaries that may reserve large virtual address ranges; a low address-space limit can make an otherwise memory-safe Go process fail during startup.

## Output and time handling

Standard output and standard error share a temporary file created inside the private job workspace. The Terraform executable is resolved only from the fixed worker-owned search path (or an explicit configured path), then checked to be a regular executable that is not group/world writable; production requires a root-owned executable. The parent worker polls the file size and process state. It kills the entire process group on wall-clock timeout or output-cap breach. Only a bounded/redacted tail is included in an exception message; the full output file is never persisted to the database.

## Workspace handling

The worker checks that the configured work root is not a symlink, resolves to the exact configured absolute path, is a directory owned by the worker UID, and can be restricted to mode `0700`. Each operation gets a fresh `0700` directory. Cleanup errors are surfaced rather than silently ignored.

The work root should be ephemeral storage (the local Compose worker uses its bounded `/tmp` tmpfs). Production orchestrators should use an ephemeral encrypted volume or tmpfs, not a shared persistent volume. Filesystem deletion is not a promise of forensic secure erasure on SSD or copy-on-write filesystems.

## Limits of the protection

These controls protect against accidental runaway processes and reduce the blast radius of a child process. They do not provide a separate kernel, mount namespace, network namespace, egress allowlist, per-job cloud credential broker or protection from a compromised provider plugin reading data mounted in the worker. Do not execute arbitrary tenant-supplied code in this worker. Those capabilities belong in a dedicated VM/microVM or equivalent runtime and controlled egress architecture.
