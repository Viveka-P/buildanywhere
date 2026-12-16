"""Run a buildanywhere corpus one project at a time under a hard dollar cap.

Usage: python corpus/run_corpus.py corpus/arm64-v1.txt --arch arm64 --cap 1.50

Cost is computed from each build.json's token counts at the model's list price.
A build is only started if the spend so far plus the worst case for one build
(the --max-tokens budget, priced as input, plus an output allowance) stays
under the cap.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# $ per million tokens (input, output), Anthropic list prices.
PRICES = {"claude-opus-5-5": (4.00, 20.00)}
TRIPLES = {"arm64": "aarch64-linux-gnu", "x86_64": "x86_64-linux-gnu", "riscv64": "riscv64-linux-gnu"}


def cost(build: dict) -> float:
    pin, pout = PRICES[build["model"]]
    t = build["tokens"]
    return (t["input"] * pin + t["output"] * pout) / 1e6


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--arch", default="arm64")
    ap.add_argument("--cap", type=float, default=1.50)
    ap.add_argument("--max-iterations", type=int, default=15)
    ap.add_argument("--max-tokens", type=int, default=60_000)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--out", type=Path, default=Path("dist-corpus"))
    args = ap.parse_args()

    worst = (args.max_tokens * 4.00 + 8_000 * 20.00) / 1e6
    results_path = args.out / f"results-{args.arch}.json"
    results = json.loads(results_path.read_text()) if results_path.exists() else []
    done = {r["name"] for r in results}
    spent = sum(r["cost_usd"] for r in results)

    for line in args.corpus.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, system, repo = line.split()
        if name in done:
            continue
        if spent + worst > args.cap:
            print(f"STOP before {name}: spent ${spent:.3f}, worst case next ${worst:.2f}, cap ${args.cap:.2f}")
            break
        print(f"\n=== {name} ({system}) — spent so far ${spent:.3f}", flush=True)
        proc = subprocess.run(
            [sys.executable, "-m", "buildanywhere.cli", "build", repo, "--arch", args.arch,
             "--max-iterations", str(args.max_iterations), "--max-tokens", str(args.max_tokens),
             "--effort", args.effort, "--out", str(args.out)],
            capture_output=True, text=True)
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-6:]
        print("\n".join(tail), flush=True)
        slug = repo.rstrip("/").split("/")[-1]
        bj = args.out / f"{slug}-{TRIPLES[args.arch]}" / "build.json"
        if bj.exists():
            build = json.loads(bj.read_text())
            c = cost(build)
            r = {"name": name, "system": system, "repo": repo, "status": build["status"],
                 "iterations": build["iterations"], "tokens": build["tokens"], "cost_usd": round(c, 4),
                 "smoke_test": build.get("smoke_test"), "summary": str(bj.parent / "summary.md")}
        else:
            c = 0.0
            r = {"name": name, "system": system, "repo": repo, "status": "error",
                 "iterations": 0, "tokens": None, "cost_usd": 0.0, "error": "\n".join(tail)}
        spent += c
        results.append(r)
        args.out.mkdir(parents=True, exist_ok=True)
        results_path.write_text(json.dumps(results, indent=2) + "\n")
        print(f"--> {r['status']}  ${c:.3f}  (total ${spent:.3f})", flush=True)

    ok = sum(r["status"] == "success" for r in results)
    print(f"\n{ok}/{len(results)} succeeded, total ${spent:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
