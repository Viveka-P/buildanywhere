# buildanywhere design

Status: draft

## 1. Goal

Given a source repository and a target platform description, produce a working
binary for that target with as little human effort as possible, using an AI
agent to drive the build.

### Non-goals (for the MVP)

- Supporting every language or build system.
- Building GUI applications or full distributions.
- Running the user's software beyond a short smoke test.

## 2. User inputs

| Field | Required | Example |
| --- | --- | --- |
| Repository URL | yes | `https://github.com/jqlang/jq` |
| Git ref | no | `v1.7.1` (defaults to the default branch) |
| Architecture | yes | `x86_64`, `arm64`, `riscv64` |
| libc | no | `glibc` (default) or `musl` |
| Min glibc / kernel | no | `glibc 2.31` |
| Link mode | no | `static` (default where possible) or `dynamic` |

A later version can detect the host automatically from a one-line script the
user runs (`uname -m`, `ldd --version`).

## 3. Architecture

```
 Web UI ──► API ──► Job queue ──► Orchestrator ──► Sandbox (per job)
   ▲                                 │               ├─ cross-toolchain + sysroot
   │                                 │               ├─ source checkout
   └──── status / logs / artifact ◄──┘               └─ agent tool runner
```

- **Web UI.** Submit form, live log stream (SSE or WebSocket), result page.
- **API.** Validates input, creates a job, returns a job id.
- **Job queue.** Simple queue (Redis or Postgres-backed) with per-user limits.
- **Orchestrator.** Starts the sandbox, runs the agent loop, enforces budgets,
  collects artifacts, tears everything down.
- **Sandbox.** A container (gVisor) or Firecracker microVM built from a
  per-target base image that contains the toolchain, sysroot and common build
  tools.
- **Artifact store.** Object storage with short-lived signed download URLs.

## 4. Target images

One base image per (architecture, libc) pair, for example:

| Target | Toolchain |
| --- | --- |
| x86_64-linux-gnu | native gcc/clang |
| aarch64-linux-gnu / -musl | `aarch64-linux-gnu-gcc`, musl-cross |
| riscv64-linux-gnu / -musl | `riscv64-linux-gnu-gcc`, musl-cross |

Each image also has `qemu-user-static` for smoke tests and for build steps that
must run target code (for example code generators).

## 5. Agent loop

The agent runs with a small, explicit tool set inside the sandbox:

- `read_file`, `list_dir`, `search` — inspect the source tree.
- `run(cmd, timeout)` — run a shell command in the sandbox.
- `install_package(name)` — install from the vetted mirror only.
- `write_file` / `apply_patch` — change build config if needed.
- `inspect_binary(path)` — `file`, `readelf -h`, needed shared libraries.
- `finish(artifact_path, summary)` or `give_up(reason)`.

Loop:

1. Detect the build system from files (Makefile, CMakeLists.txt, configure.ac,
   meson.build) and the README.
2. Configure for cross-compilation (`--host=`, CMake toolchain file, `CC=`...).
3. Build. On failure, read the error, decide a fix (missing dependency, wrong
   flag, host/target confusion), apply it, retry.
4. Verify the binary matches the requested architecture and ABI.
5. Smoke test under QEMU (`--version` or `--help`).
6. Produce a summary of every change it made to the source or flags.

Budgets: maximum iterations, maximum tokens and maximum wall-clock time per
job. When a budget runs out, the agent must call `give_up` with a reason.

## 6. Outputs

- The binary (or a tarball if there are several).
- Full build log, including every command the agent ran.
- SHA-256 checksum.
- Plain-English summary of the build and any patches.
- Machine-readable `build.json` with toolchain versions, flags and patches, as
  a first step towards reproducible builds.

## 7. Security model

Threats: malicious build scripts, sandbox escape, data exfiltration, abuse as
free compute, prompt injection from repository content.

Mitigations:

- One fresh sandbox per job, no reuse, destroyed after the job.
- gVisor or Firecracker isolation, non-root user, read-only base image.
- Network: source fetch happens before the build step; the build step can only
  reach a package mirror allowlist.
- Resource limits: CPU, memory, disk, process count, wall clock.
- The agent holds no secrets; the orchestrator holds credentials outside the
  sandbox.
- Repository content is treated as untrusted data in the agent prompt; the
  agent cannot widen its own tool permissions or budgets.
- Rate limits and accounts to prevent abuse.

## 8. MVP plan

1. Base images for x86_64, arm64 and riscv64 (glibc and musl).
2. CLI prototype: `buildanywhere build <repo> --arch arm64` running the agent
   loop locally in Docker.
3. A test corpus of 10–20 small C projects (Make, CMake, Autotools) and a
   success-rate metric.
4. Orchestrator and job queue.
5. Minimal web UI with live logs and downloads.

## 9. Open questions

- Which model and tool-use framework to use for the agent.
- Firecracker vs gVisor for isolation and cost.
- How users supply custom toolchains/sysroots for exotic targets.
- Caching of dependencies and toolchains between jobs without breaking isolation.
- Signing artifacts (for example Sigstore) and reproducibility guarantees.
