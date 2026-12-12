"""Supported build targets and their sandbox images."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

# ELF e_machine values, used to verify the produced binary.
EM_X86_64 = 62
EM_AARCH64 = 183
EM_RISCV = 243


@dataclass(frozen=True)
class Target:
    arch: str            # user-facing name, e.g. "arm64"
    triple: str          # GNU triple, e.g. "aarch64-linux-gnu"
    libc: str            # "glibc" or "musl"
    elf_machine: int     # expected ELF e_machine
    elf_class: int       # 1 = 32-bit, 2 = 64-bit
    qemu: str            # qemu-user binary inside the image

    @property
    def image(self) -> str:
        return f"buildanywhere/{self.triple}:dev"

    @property
    def dockerfile(self) -> str:
        return f"{self.triple}.Dockerfile"

    def dockerfile_text(self) -> str:
        return resources.files("buildanywhere.images").joinpath(self.dockerfile).read_text()


ARCH_ALIASES = {
    "arm64": "arm64",
    "aarch64": "arm64",
}

# Milestone 1 ships arm64/glibc only. x86_64 and riscv64 follow the same pattern:
# add a Dockerfile under images/ and an entry here.
TARGETS = {
    ("arm64", "glibc"): Target(
        arch="arm64",
        triple="aarch64-linux-gnu",
        libc="glibc",
        elf_machine=EM_AARCH64,
        elf_class=2,
        qemu="qemu-aarch64-static",
    ),
}


def resolve(arch: str, libc: str = "glibc") -> Target:
    key = (ARCH_ALIASES.get(arch.lower(), arch.lower()), libc.lower())
    try:
        return TARGETS[key]
    except KeyError:
        supported = ", ".join(f"{a}/{l}" for a, l in TARGETS)
        raise ValueError(f"unsupported target {arch}/{libc}; supported: {supported}") from None
