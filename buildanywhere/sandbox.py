"""A throwaway Docker container that holds the source tree and runs build commands.

Security notes (prototype level, see docs/design.md section 7):
- The source is fetched on the host before the sandbox starts; the container
  itself runs with ``--network none``.
- The container is non-root, drops all capabilities, has a read-only root
  filesystem, and has CPU, memory and process limits.
- Every file operation goes through ``docker exec`` so that symlinks planted in
  the repository resolve inside the container, never on the host.
- The container and the host copy of the source are removed afterwards.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from .targets import Target

WORKDIR = "/work/src"


class SandboxError(RuntimeError):
    pass


@dataclass
class RunResult:
    exit_code: int
    output: str
    timed_out: bool = False


@dataclass
class Limits:
    cpus: str = "2"
    memory: str = "4g"
    pids: int = 1024
    tmp_size: str = "2g"


def _docker(*args: str, input: bytes | None = None, timeout: float | None = None,
            check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["docker", *args], input=input, capture_output=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise SandboxError(f"docker {args[0]} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc


def ensure_image(target: Target, rebuild: bool = False, log=print) -> None:
    """Build the target image from the bundled Dockerfile if it is missing."""
    have = _docker("image", "inspect", target.image, check=False).returncode == 0
    if have and not rebuild:
        return
    log(f"building sandbox image {target.image} (first run only, a few minutes)...")
    with tempfile.TemporaryDirectory() as ctx:
        Path(ctx, "Dockerfile").write_text(target.dockerfile_text())
        proc = subprocess.run(["docker", "build", "-t", target.image, ctx])
        if proc.returncode != 0:
            raise SandboxError(f"failed to build image {target.image}")


def fetch_source(repo: str, ref: str | None, dest: Path) -> str:
    """Shallow-clone the repository on the host. Returns the resolved commit."""
    cmd = ["git", "clone", "--depth", "1", "--no-tags", "--recurse-submodules", "--shallow-submodules"]
    if ref:
        cmd += ["--branch", ref]
    cmd += ["--", repo, str(dest)]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise SandboxError(f"git clone failed: {proc.stderr.strip()}")
    head = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"],
                          capture_output=True, text=True, check=True)
    return head.stdout.strip()


class Sandbox:
    """Context manager around one build container."""

    def __init__(self, target: Target, source_dir: Path, limits: Limits | None = None):
        self.target = target
        self.source_dir = source_dir
        self.limits = limits or Limits()
        self.name = f"buildanywhere-{uuid.uuid4().hex[:12]}"
        self.started = False

    def __enter__(self) -> "Sandbox":
        uid, gid = os.getuid(), os.getgid()
        # Run as the host user so the bind-mounted tree stays writable and
        # cleanable; root on the host is mapped to the image's builder user.
        user = f"{uid}:{gid}" if uid != 0 else "10001:10001"
        if uid == 0:
            for p in [self.source_dir, *self.source_dir.rglob("*")]:
                try:
                    os.lchown(p, 10001, 10001)
                except OSError:
                    pass
        lim = self.limits
        _docker(
            "run", "-d", "--rm", "--name", self.name,
            "--network", "none",
            "--user", user,
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--read-only",
            "--tmpfs", f"/tmp:rw,exec,size={lim.tmp_size}",
            "--cpus", lim.cpus, "--memory", lim.memory, "--pids-limit", str(lim.pids),
            "-e", "HOME=/tmp",
            "-v", f"{self.source_dir}:{WORKDIR}:rw",
            "-w", WORKDIR,
            self.target.image, "sleep", "infinity",
        )
        self.started = True
        return self

    def __exit__(self, *exc) -> None:
        if self.started:
            _docker("rm", "-f", self.name, check=False)
            self.started = False

    # -- primitives used by the agent tools ---------------------------------

    def run(self, cmd: str, timeout: float = 600, cwd: str = WORKDIR) -> RunResult:
        """Run a shell command inside the container, merging stdout and stderr."""
        # coreutils `timeout` inside the container kills the whole command tree.
        secs = str(max(1, int(timeout)))
        args = ["docker", "exec", "-w", cwd, self.name,
                "timeout", "-k", "5", secs, "bash", "-lc", cmd]
        try:
            proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=timeout + 30)
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode(errors="replace")
            return RunResult(exit_code=124, output=out, timed_out=True)
        out = proc.stdout.decode(errors="replace")
        return RunResult(exit_code=proc.returncode, output=out, timed_out=proc.returncode == 124)

    def read_bytes(self, path: str, limit: int | None = None) -> bytes:
        cmd = ["exec", "-w", WORKDIR, self.name]
        cmd += ["head", "-c", str(limit), "--", path] if limit else ["cat", "--", path]
        proc = _docker(*cmd, check=False)
        if proc.returncode != 0:
            raise SandboxError(proc.stderr.decode(errors="replace").strip() or f"cannot read {path}")
        return proc.stdout

    def write_text(self, path: str, content: str) -> None:
        proc = _docker("exec", "-i", "-w", WORKDIR, self.name, "sh", "-c",
                       'mkdir -p "$(dirname -- "$1")" && cat > "$1"', "_", path,
                       input=content.encode(), check=False)
        if proc.returncode != 0:
            raise SandboxError(proc.stderr.decode(errors="replace").strip() or f"cannot write {path}")

    def copy_out(self, path: str, dest: Path) -> None:
        """Copy a regular file out of the sandbox by streaming its bytes."""
        check = self.run(f"test -f {shlex.quote(path)} && test ! -L {shlex.quote(path)}", timeout=30)
        if check.exit_code != 0:
            raise SandboxError(f"{path} is not a regular file")
        dest.write_bytes(self.read_bytes(path))
        dest.chmod(0o755)


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
