# buildanywhere

**Tell it your architecture. Get a binary that runs.**

buildanywhere is a website where you paste the URL of an open-source repository,
pick the architecture of your host (for example `arm64` or `riscv64`), and an AI
agent builds a compatible executable for you inside a throwaway sandbox. You get
back the binary, the full build log and a checksum.

No more hunting for cross-toolchains, fighting `./configure` flags, or reading
a wall of compiler errors at 2 AM.

## Why

Building open-source software for a non-x86 or custom target is still mostly
manual: find a toolchain and sysroot, work out the build system, fix missing
dependencies, patch flags, retry. Pieces exist (QEMU, Docker buildx,
cross-compilers), but nothing drives the whole loop for you. That loop is
exactly what an agent is good at.

## How it works

1. **Request.** You give a repo URL (and optional ref), the target architecture,
   and optionally the libc (glibc or musl) and minimum OS/kernel version.
2. **Sandbox.** The backend starts an isolated, network-restricted container or
   microVM with the right cross-toolchain and sysroot for that target. QEMU
   user-mode emulation is used only when cross-compiling is not possible.
3. **Agent build loop.** The agent reads the project's README and build files,
   detects the build system (Make, CMake, Autotools, Meson...), installs
   dependencies, runs the build, reads errors, adjusts flags or config, and
   retries within a fixed budget.
4. **Verify.** The output is checked with `file`/`readelf` to confirm the target
   architecture and ABI, and smoke-tested under QEMU where possible.
5. **Deliver.** You download the binary, the build log, a SHA-256 checksum, and
   a plain-English summary of what the agent changed. If the build fails, you
   get an explanation of why instead of just a log.

## Planned MVP

- Targets: `x86_64`, `arm64` (aarch64) and `riscv64`, Linux, glibc and musl.
- Projects: simple C projects using Make, CMake or Autotools.
- Output: statically linked binary where possible, plus log, checksum and summary.
- Web UI: one form, a live build log, and a download page.

Later: more architectures, C++/Rust/Go, user-supplied toolchains and sysroots
for custom targets, reproducible builds and signed artifacts.

## Try the CLI prototype

Milestone 1 is a command-line prototype that runs the agent build loop locally
in Docker. It currently supports **arm64 (aarch64) Linux with glibc** and is
aimed at small C projects (Make, CMake, Autotools, Meson).

Requirements: Python 3.10+, Docker, git, and Claude API credentials
(`ant auth login`, or set `ANTHROPIC_API_KEY`).

```sh
pip install -e .
buildanywhere build https://github.com/antirez/kilo --arch arm64
```

The first run builds the sandbox image (`buildanywhere/aarch64-linux-gnu:dev`,
Ubuntu 24.04 with the cross toolchain and `qemu-user-static`). The source is
cloned on the host, then the agent works inside a container with no network,
no capabilities, a read-only root filesystem and CPU, memory and process limits.

Outputs land in `dist/<project>-<triple>/`:

| File | Contents |
| --- | --- |
| `<binary>` | The executable, verified to be an ELF for the requested target |
| `SHA256SUMS` | Checksum of the binary |
| `summary.md` | What the agent did, any changes it made, and the smoke test, or why it failed |
| `build.log` | The agent's notes and the full output of every command it ran |
| `build.json` | Machine-readable record: commit, toolchain, model, commands, tokens |
| `source.patch` | Any changes the agent made to tracked source files |

Useful flags: `--ref v1.2.3`, `--link dynamic`, `--model`, `--effort`,
`--max-iterations`, `--max-minutes`, `--max-tokens`, `--cpus`, `--memory`.

Tests (the end-to-end ones use a scripted stand-in for the model, so they need
Docker but no API key):

```sh
pip install -e '.[dev]'
pytest
```

## Security

Every build runs untrusted code, so security is a core design constraint:

- One fresh sandbox per job, destroyed afterwards. Nothing is shared between jobs.
- No outbound network during the build step except a vetted package mirror.
- CPU, memory, disk and wall-clock limits on every job.
- The agent has no credentials and can only act inside the sandbox.
- Artifacts are scanned and served from separate storage with short-lived links.

See [docs/design.md](docs/design.md) for the full design.

## Status

Early prototype: the CLI for arm64 works end to end; x86_64 and riscv64 images, the test corpus and the web service come next. Contributions and ideas are welcome via issues.

## License

[MIT](LICENSE)
