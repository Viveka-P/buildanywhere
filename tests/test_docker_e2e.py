"""End-to-end test of the CLI, sandbox and outputs with a scripted stand-in for Claude.

The scripted client replays the tool calls a model would make, so this runs
without an API key. It needs Docker and builds the arm64 image on first run.
"""

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from buildanywhere.cli import main

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "hello-make"

pytestmark = pytest.mark.docker


def _docker_ok():
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


if not _docker_ok():
    pytest.skip("Docker is not available", allow_module_level=True)


class ScriptedClient:
    """Mimics client.beta.messages.create by returning one tool call per round."""

    def __init__(self, calls):
        self.calls = list(calls)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        name, args = self.calls.pop(0)
        block = SimpleNamespace(type="tool_use", id=f"toolu_{len(self.requests)}", name=name, input=args)
        return SimpleNamespace(
            content=[block], stop_reason="tool_use",
            usage=SimpleNamespace(input_tokens=100, output_tokens=20,
                                  cache_read_input_tokens=0, cache_creation_input_tokens=0),
        )


@pytest.fixture
def repo(tmp_path):
    src = tmp_path / "hello"
    shutil.copytree(EXAMPLE, src)
    git = ["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-qm", "init"], check=True)
    return src


def test_scripted_arm64_build(repo, tmp_path):
    client = ScriptedClient([
        ("list_dir", {"path": "."}),
        ("read_file", {"path": "Makefile"}),
        ("run", {"cmd": "make CC=aarch64-linux-gnu-gcc LDFLAGS=-static"}),
        ("inspect_binary", {"path": "hello"}),
        ("run", {"cmd": "timeout 10 qemu-aarch64-static ./hello --version"}),
        ("finish", {"artifact_path": "hello", "summary": "Built with make CC=aarch64-linux-gnu-gcc LDFLAGS=-static.",
                    "smoke_test": "qemu-aarch64-static ./hello --version -> hello 1.0"}),
    ])
    out = tmp_path / "dist"
    rc = main(["build", str(repo), "--arch", "arm64", "--out", str(out)], client_factory=lambda: client)
    assert rc == 0

    d = out / "hello-aarch64-linux-gnu"
    build = json.loads((d / "build.json").read_text())
    assert build["status"] == "success"
    assert build["target"]["triple"] == "aarch64-linux-gnu"
    assert "aarch64-linux-gnu-gcc" in build["toolchain"]
    data = (d / "hello").read_bytes()
    assert data[:4] == b"\x7fELF" and int.from_bytes(data[18:20], "little") == 183
    assert build["artifact"]["sha256"] in (d / "SHA256SUMS").read_text()
    log = (d / "build.log").read_text()
    assert "hello 1.0" in log
    # The tool output the model saw included the inspect result (4th tool result).
    msgs = client.requests[-1]["messages"]
    results = [m["content"][0]["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], list)]
    assert "matches requested target aarch64-linux-gnu: yes" in results[3]
    assert "(none: static)" in results[3]


def test_finish_rejects_wrong_arch_and_network_is_off(repo, tmp_path):
    client = ScriptedClient([
        ("run", {"cmd": "make"}),  # native x86_64 build: wrong target
        ("finish", {"artifact_path": "hello", "summary": "native build"}),
        ("run", {"cmd": "getent hosts github.com || echo NO-DNS; cat /proc/net/route | wc -l"}),
        ("write_file", {"path": "/etc/passwd", "content": "x"}),
        ("give_up", {"reason": "test give up"}),
    ])
    out = tmp_path / "dist"
    rc = main(["build", str(repo), "--arch", "arm64", "--out", str(out)], client_factory=lambda: client)
    assert rc == 1

    msgs = client.requests[-1]["messages"]
    results = [m["content"][0]["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], list)]
    assert results[1].startswith("REJECTED")
    assert "NO-DNS" in results[2]
    assert "outside the allowed directories" in results[3]
    build = json.loads((out / "hello-aarch64-linux-gnu" / "build.json").read_text())
    assert build["status"] == "failed" and build["failure_reason"] == "test give up"
