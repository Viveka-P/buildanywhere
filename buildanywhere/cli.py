"""Command-line entry point: ``buildanywhere build <repo> --arch arm64``."""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .agent import DEFAULT_MODEL, Budget, BuildAgent
from .outputs import collect
from .sandbox import Limits, Sandbox, SandboxError, ensure_image, fetch_source, remove_tree
from .targets import TARGETS, resolve


def _default_client() -> Any:
    import anthropic
    return anthropic.Anthropic()


def _repo_slug(repo: str) -> str:
    name = repo.rstrip("/").rsplit("/", 1)[-1]
    name = re.sub(r"\.git$", "", name)
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "project"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="buildanywhere",
                                description="Cross-build an open-source project with an AI agent.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="build a repository for a target architecture")
    b.add_argument("repo", help="git URL of the repository (or a local path)")
    b.add_argument("--arch", required=True, help="target architecture: x86_64, arm64 or riscv64")
    b.add_argument("--ref", help="branch or tag to build (default: the default branch)")
    b.add_argument("--libc", default="glibc", help="target libc (default: glibc)")
    b.add_argument("--link", choices=["static", "dynamic"], default="static",
                   help="preferred link mode (default: static)")
    b.add_argument("--out", type=Path, default=Path("dist"), help="output directory (default: ./dist)")
    b.add_argument("--model", default=DEFAULT_MODEL, help=f"Claude model (default: {DEFAULT_MODEL})")
    b.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"],
                   help="model effort level (default: high)")
    b.add_argument("--max-iterations", type=int, default=40, help="max agent tool rounds (default: 40)")
    b.add_argument("--max-minutes", type=int, default=45, help="wall-clock budget (default: 45)")
    b.add_argument("--max-tokens", type=int, default=2_000_000,
                   help="total input+output token budget (default: 2,000,000)")
    b.add_argument("--max-packages", type=int, default=60,
                   help="max packages the agent may install (default: 60)")
    b.add_argument("--cpus", default="2", help="sandbox CPU limit (default: 2)")
    b.add_argument("--memory", default="4g", help="sandbox memory limit (default: 4g)")
    b.add_argument("--rebuild-image", action="store_true", help="rebuild the sandbox image first")

    sub.add_parser("targets", help="list supported targets")
    return p


def cmd_build(args: argparse.Namespace, client_factory: Callable[[], Any]) -> int:
    try:
        target = resolve(args.arch, args.libc)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    log_lines: list[str] = []

    def log(msg: str) -> None:
        log_lines.append(msg)
        print(msg, flush=True)

    started = datetime.now(timezone.utc)
    out_dir = args.out / f"{_repo_slug(args.repo)}-{target.triple}"
    ensure_image(target, rebuild=args.rebuild_image, log=log)
    client = client_factory()

    src = Path(tempfile.mkdtemp(prefix="buildanywhere-src-"))
    try:
        log(f"fetching {args.repo}{' @ ' + args.ref if args.ref else ''} ...")
        commit = fetch_source(args.repo, args.ref, src / "src")
        log(f"commit {commit}")
        limits = Limits(cpus=args.cpus, memory=args.memory)
        with Sandbox(target, src / "src", limits) as sb:
            log(f"sandbox {sb.name} started ({target.image}, network disabled)")
            agent = BuildAgent(
                client, sb, target, model=args.model, effort=args.effort, link=args.link,
                budget=Budget(max_iterations=args.max_iterations, max_tokens=args.max_tokens,
                              max_seconds=args.max_minutes * 60,
                              max_packages=args.max_packages),
                log=log,
            )
            task = (
                f"Build this project for {target.arch} Linux ({target.triple}, {target.libc}).\n"
                f"Repository: {args.repo}\nCommit: {commit}\n"
                f"Preferred link mode: {args.link}.\n"
                "Start by inspecting the source tree."
            )
            result = agent.run(task)
            build = collect(out_dir, sandbox=sb, target=target, result=result, repo=args.repo,
                            ref=args.ref, commit=commit, model=args.model, log_lines=log_lines,
                            started=started)
    except SandboxError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        remove_tree(src)

    print()
    if result.status == "success":
        art = build["artifact"]
        print(f"OK  {out_dir / art['name']}")
        print(f"    sha256 {art['sha256']}")
    else:
        print(f"FAILED  {result.reason}")
    print(f"    {result.iterations} rounds, {result.input_tokens:,} input / "
          f"{result.output_tokens:,} output tokens")
    print(f"    outputs in {out_dir}/ (summary.md, build.log, build.json)")
    return 0 if result.status == "success" else 1


def main(argv: list[str] | None = None, client_factory: Callable[[], Any] = _default_client) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "targets":
        for (arch, libc), t in TARGETS.items():
            print(f"{arch:8} {libc:6} {t.triple:20} image {t.image}")
        return 0
    return cmd_build(args, client_factory)


if __name__ == "__main__":
    sys.exit(main())
