import struct

import pytest

from buildanywhere.agent import _resolve_path, _truncate
from buildanywhere.cli import _repo_slug
from buildanywhere.elf import parse_header
from buildanywhere.targets import EM_AARCH64, resolve


def _elf(machine, cls=2, enc=1, etype=2):
    ident = b"\x7fELF" + bytes([cls, enc, 1, 0]) + b"\0" * 8
    fmt = "<HH" if enc == 1 else ">HH"
    return ident + struct.pack(fmt, etype, machine) + b"\0" * 40


def test_parse_header_aarch64():
    h = parse_header(_elf(EM_AARCH64))
    assert h.machine == EM_AARCH64 and h.elf_class == 2 and h.little_endian
    assert "aarch64" in h.describe()


def test_parse_header_rejects_non_elf():
    assert parse_header(b"#!/bin/sh\necho hi\n") is None
    assert parse_header(b"") is None


def test_resolve_target_aliases():
    assert resolve("arm64").triple == "aarch64-linux-gnu"
    assert resolve("AArch64").triple == "aarch64-linux-gnu"
    assert resolve("amd64").triple == "x86_64-linux-gnu"
    assert resolve("riscv64").triple == "riscv64-linux-gnu"
    with pytest.raises(ValueError):
        resolve("mips")
    with pytest.raises(ValueError):
        resolve("arm64", "musl")


def test_resolve_path_stays_in_sandbox_dirs():
    assert _resolve_path("src/main.c") == "/work/src/src/main.c"
    assert _resolve_path(None) == "/work/src"
    assert _resolve_path("/usr/include/stdio.h") == "/usr/include/stdio.h"
    with pytest.raises(ValueError):
        _resolve_path("../../../proc/self/environ")
    with pytest.raises(ValueError):
        _resolve_path("/usr/bin/evil", writable=True)


def test_truncate_keeps_head_and_tail():
    text = "A" * 5000 + "B" * 20000 + "C" * 5000
    out = _truncate(text, 1000)
    assert out.startswith("A") and out.endswith("C") and "omitted" in out
    assert _truncate("short") == "short"


def test_repo_slug():
    assert _repo_slug("https://github.com/jqlang/jq.git") == "jq"
    assert _repo_slug("https://github.com/antirez/kilo/") == "kilo"


def test_package_name_validation():
    from buildanywhere.sandbox import PACKAGE_RE
    for ok in ["zlib1g-dev:arm64", "libstdc++-13-dev", "pkg-config", "libssl-dev:riscv64"]:
        assert PACKAGE_RE.match(ok), ok
    for bad in ["curl; rm -rf /", "-oFoo=bar", "pkg:mips", "../x", "Foo", "a b", ""]:
        assert not PACKAGE_RE.match(bad), bad


def test_image_files_are_packaged():
    from buildanywhere.targets import Target
    files = Target.image_files()
    assert "ARG TRIPLE" in files["cross.Dockerfile"] and "ports.ubuntu.com" in files["setup-apt.sh"]
