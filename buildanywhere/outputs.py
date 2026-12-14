"""Write the build outputs: binary, checksum, log, summary and build.json."""

from __future__ import annotations

import hashlib
import json
import posixpath
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .agent import AgentResult
from .sandbox import Sandbox
from .targets import Target


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(out_dir: Path, *, sandbox: Sandbox, target: Target, result: AgentResult,
            repo: str, ref: str | None, commit: str, model: str, log_lines: list[str],
            started: datetime) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)

    # Source changes the agent made (tracked files only, plus a list of new files).
    diff = sandbox.run("git -c safe.directory='*' diff --no-color", timeout=60).output
    untracked = sandbox.run(
        "git -c safe.directory='*' status --porcelain --untracked-files=normal | grep '^??' | cut -c4- | head -50",
        timeout=60).output.split()
    toolchain = sandbox.run(f"{target.triple}-gcc --version | head -1", timeout=30).output.strip()

    build: dict[str, Any] = {
        "buildanywhere_version": __import__("buildanywhere").__version__,
        "status": result.status,
        "repo": repo,
        "ref": ref,
        "commit": commit,
        "target": {"arch": target.arch, "triple": target.triple, "libc": target.libc},
        "image": target.image,
        "toolchain": toolchain,
        "model": model,
        "iterations": result.iterations,
        "tokens": {"input": result.input_tokens, "output": result.output_tokens},
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "packages_installed": result.packages,
        "commands": [{k: v for k, v in c.items() if k != "output"} for c in result.commands],
        "source_patch": "source.patch" if diff.strip() else None,
        "new_files": untracked,
    }

    if result.status == "success" and result.artifact_path:
        name = posixpath.basename(result.artifact_path)
        binary = out_dir / name
        sandbox.copy_out(result.artifact_path, binary)
        digest = sha256_file(binary)
        (out_dir / "SHA256SUMS").write_text(f"{digest}  {name}\n")
        build["artifact"] = {"name": name, "sha256": digest, "size": binary.stat().st_size,
                             "path_in_sandbox": result.artifact_path}
        build["smoke_test"] = result.smoke_test
        summary = f"# Build succeeded\n\n{result.summary}\n"
        if result.smoke_test:
            summary += f"\n## Smoke test\n\n```\n{result.smoke_test}\n```\n"
        summary += f"\nSHA-256: `{digest}`\n"
    else:
        build["failure_reason"] = result.reason
        summary = f"# Build failed\n\n{result.reason}\n"

    if diff.strip():
        (out_dir / "source.patch").write_text(diff)

    (out_dir / "summary.md").write_text(summary)
    (out_dir / "build.json").write_text(json.dumps(build, indent=2) + "\n")

    log = list(log_lines)
    log.append("\n===== full command output =====")
    for c in result.commands:
        log.append(f"\n$ {c['cmd']}\n[exit {c['exit_code']}{', timed out' if c['timed_out'] else ''}, {c['seconds']}s]")
        log.append(c["output"].rstrip())
    (out_dir / "build.log").write_text("\n".join(log) + "\n")
    return build
