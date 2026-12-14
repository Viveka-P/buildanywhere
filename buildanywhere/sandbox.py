"""A throwaway Docker container that holds the source tree and runs build commands.

Security notes (prototype level, see docs/design.md section 7):
- The source is fetched on the host before the sandbox starts; the container
  itself runs with ``--network none`` for its whole life.
- Build commands run as a non-root user with ``no-new-privileges`` and CPU,
  memory and process limits. Only a minimal capability set is kept, for the
  root-run ``apt-get install`` step of ``install_packages``.
- Packages are downloaded by a separate short-lived "fetcher" container that
  only runs apt against the image's Ubuntu archive sources, with no access to
  the source tree. The sandbox then installs them offline.
- Every file operation goes through ``docker exec`` so that symlinks planted in
  the repository resolve inside the container, never on the host.
- The container and the host copy of the source are removed afterwards.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from .targets import Target

WORKDIR = "/work/src"

# Ubuntu package names, optionally with an architecture qualifier.
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,99}(:(amd64|arm64|riscv64|all|native))?$")
MAX_PACKAGES_PER_CALL = 20

# Capabilities the root-run apt/dpkg step needs. The non-root build user cannot
# use them: it has none in its effective set and no-new-privileges is set.
APT_CAPS = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "SETUID", "SETGID")
APT_OPTS = ["-o", "APT::Sandbox::User=root", "-o", "Dpkg::Use-Pty=0"]

# Target-architecture packages the cross toolchain already provides; never unpacked.
TOOLCHAIN_PROVIDED = (r"^(libc6|libc6-dev|libc-dev-bin|libgcc-s1|gcc-[0-9]+-base|libstdc\+\+6|"
                      r"libstdc\+\+-[0-9]+-dev|libcrypt1|libcrypt-dev|linux-libc-dev|rpcsvc-proto|"
                      r"libgomp1|libatomic1|libasan[0-9]+|libubsan1|libitm1|liblsan0|libtsan[0-9]+)$")

# Runs in the fetcher container. Downloads native packages into apt's cache and
# foreign-architecture packages plus their same-arch dependency closure into
# /out/foreign. "$@" holds apt options; PKGS were validated by PACKAGE_RE.
FETCH_SCRIPT = r"""
set -eo pipefail
apt-get "$@" update -qq
native=(); foreign=()
for p in $PKGS; do
  case "$p" in *:"$FOREIGN_ARCH") foreign+=("$p") ;; *) native+=("$p") ;; esac
done
if [ ${#native[@]} -gt 0 ]; then
  apt-get "$@" install -y -qq --download-only --no-install-recommends -- "${native[@]}"
fi
if [ ${#foreign[@]} -gt 0 ]; then
  for p in "${foreign[@]}"; do
    apt-cache policy "$p" | grep 'Candidate: [^(]' >/dev/null || { echo "E: no such package: $p"; exit 100; }
  done
  mapfile -t deps < <(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts \
      --no-breaks --no-replaces --no-enhances "${foreign[@]}" \
    | grep -v '^ ' | tr -d '<>' | grep ":$FOREIGN_ARCH\$" | sed "s/:$FOREIGN_ARCH\$//" \
    | grep -Ev "$EXCLUDE" | sort -u)
  want=()
  for d in "${deps[@]}"; do
    # Skip virtual packages (no candidate of their own).
    apt-cache policy "$d:$FOREIGN_ARCH" | grep 'Candidate: [^(]' >/dev/null && want+=("$d:$FOREIGN_ARCH")
  done
  cd /out/foreign
  echo "downloading for $FOREIGN_ARCH: ${want[*]}"
  apt-get "$@" download -qq -- "${want[@]}"
fi
"""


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
        for name, text in target.image_files().items():
            Path(ctx, name).write_text(text)
        cmd = ["docker", "build", "-t", target.image, "-f", str(Path(ctx, "cross.Dockerfile"))]
        for k, v in target.build_args().items():
            cmd += ["--build-arg", f"{k}={v}"]
        proc = subprocess.run([*cmd, ctx])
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
            *[a for c in APT_CAPS for a in ("--cap-add", c)],
            "--security-opt", "no-new-privileges",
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

    def install_packages(self, names: list[str], timeout: float = 900) -> RunResult:
        """Install Ubuntu packages: download in a fetcher container, install offline here.

        Native (amd64) packages go through apt as usual. Packages for a foreign
        target architecture (``name:arm64``) are unpacked with ``dpkg-deb -x``
        together with their same-architecture dependencies, minus the libc and
        compiler runtime that the cross toolchain already provides. This avoids
        apt's multiarch version lock, which breaks whenever the ports archive
        lags behind the amd64 archive (common for riscv64).
        """
        bad = [n for n in names if not PACKAGE_RE.match(n)]
        if bad:
            raise SandboxError(f"invalid package name(s): {', '.join(bad)}")
        if not names:
            raise SandboxError("no packages given")
        if len(names) > MAX_PACKAGES_PER_CALL:
            raise SandboxError(f"at most {MAX_PACKAGES_PER_CALL} packages per call")

        apt_opts = list(APT_OPTS)
        proxy = os.environ.get("BUILDANYWHERE_APT_PROXY")
        if proxy:
            apt_opts += ["-o", f"Acquire::http::Proxy={proxy}"]
        foreign_arch = self.target.deb_arch if self.target.deb_arch != "amd64" else "none"

        with tempfile.TemporaryDirectory(prefix="buildanywhere-apt-") as tmp:
            lists, archives, foreign = Path(tmp, "lists"), Path(tmp, "archives"), Path(tmp, "foreign")
            for d in (lists, archives / "partial", foreign):
                d.mkdir(parents=True)
            fetch = [
                "docker", "run", "--rm", "--user", "0",
                "--cap-drop", "ALL", "--cap-add", "CHOWN", "--cap-add", "DAC_OVERRIDE",
                "--cap-add", "FOWNER", "--security-opt", "no-new-privileges",
                "--memory", "1g", "--pids-limit", "256",
                "-e", f"PKGS={' '.join(names)}", "-e", f"FOREIGN_ARCH={foreign_arch}",
                "-e", f"EXCLUDE={TOOLCHAIN_PROVIDED}",
                "-v", f"{lists}:/var/lib/apt/lists",
                "-v", f"{archives}:/var/cache/apt/archives",
                "-v", f"{foreign}:/out/foreign",
                self.target.image, "bash", "-c", FETCH_SCRIPT, "_", *apt_opts,
            ]
            try:
                proc = subprocess.run(fetch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      timeout=timeout)
            except subprocess.TimeoutExpired:
                return RunResult(124, "package download timed out", timed_out=True)
            out = proc.stdout.decode(errors="replace")
            if proc.returncode != 0:
                return RunResult(proc.returncode, f"download failed:\n{out}")

            native = [n for n in names if not n.endswith(f":{foreign_arch}")]
            if native:
                _docker("cp", f"{lists}/.", f"{self.name}:/var/lib/apt/lists/")
                _docker("cp", f"{archives}/.", f"{self.name}:/var/cache/apt/archives/")
                install = ["docker", "exec", "-u", "0", self.name, "apt-get", *APT_OPTS, "install",
                           "-y", "-q", "--no-download", "--no-install-recommends", "--", *native]
                proc = subprocess.run(install, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      timeout=timeout)
                out += proc.stdout.decode(errors="replace")
                _docker("exec", "-u", "0", self.name, "sh", "-c",
                        "rm -rf /var/cache/apt/archives/*.deb", check=False)
                if proc.returncode != 0:
                    return RunResult(proc.returncode, out)

            if any(foreign.glob("*.deb")):
                _docker("cp", f"{foreign}/.", f"{self.name}:/var/tmp/ba-foreign/")
                proc = subprocess.run(
                    ["docker", "exec", "-u", "0", self.name, "sh", "-c",
                     'set -e; for f in /var/tmp/ba-foreign/*.deb; do dpkg-deb -x "$f" /; '
                     'echo "unpacked $(basename "$f")"; done; rm -rf /var/tmp/ba-foreign'],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
                out += proc.stdout.decode(errors="replace")
                if proc.returncode != 0:
                    return RunResult(proc.returncode, out)
        return RunResult(0, out)

    def copy_out(self, path: str, dest: Path) -> None:
        """Copy a regular file out of the sandbox by streaming its bytes."""
        check = self.run(f"test -f {shlex.quote(path)} && test ! -L {shlex.quote(path)}", timeout=30)
        if check.exit_code != 0:
            raise SandboxError(f"{path} is not a regular file")
        dest.write_bytes(self.read_bytes(path))
        dest.chmod(0o755)


def remove_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
