"""Supported build targets and their sandbox images."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources

# ELF e_machine values, used to verify the produced binary.
EM_X86_64 = 62
EM_AARCH64 = 183
EM_RISCV = 243

IMAGE_FILES = ("cross.Dockerfile", "setup-apt.sh")


@dataclass(frozen=True)
class Target:
    arch: str              # user-facing name, e.g. "arm64"
    triple: str            # GNU triple, e.g. "aarch64-linux-gnu"
    libc: str              # "glibc" or "musl"
    deb_arch: str          # Debian/Ubuntu architecture name, e.g. "arm64"
    cmake_processor: str   # CMAKE_SYSTEM_PROCESSOR value
    elf_machine: int       # expected ELF e_machine
    elf_class: int         # 1 = 32-bit, 2 = 64-bit
    qemu: str              # qemu-user binary inside the image
    sysroot: str           # where the target's libc headers and libraries live
    cross_packages: tuple[str, ...] = field(default_factory=tuple)

    @property
    def image(self) -> str:
        return f"buildanywhere/{self.triple}:dev"

    def build_args(self) -> dict[str, str]:
        return {
            "TRIPLE": self.triple,
            "DEB_ARCH": self.deb_arch,
            "CROSS_PACKAGES": " ".join(self.cross_packages),
            "QEMU": self.qemu,
            "SYSROOT": self.sysroot,
        }

    @staticmethod
    def image_files() -> dict[str, str]:
        pkg = resources.files("buildanywhere.images")
        return {name: pkg.joinpath(name).read_text() for name in IMAGE_FILES}


ARCH_ALIASES = {
    "arm64": "arm64",
    "aarch64": "arm64",
    "x86_64": "x86_64",
    "amd64": "x86_64",
    "x64": "x86_64",
    "riscv64": "riscv64",
    "riscv": "riscv64",
}

TARGETS = {
    ("x86_64", "glibc"): Target(
        arch="x86_64",
        triple="x86_64-linux-gnu",
        libc="glibc",
        deb_arch="amd64",
        cmake_processor="x86_64",
        elf_machine=EM_X86_64,
        elf_class=2,
        qemu="qemu-x86_64-static",
        sysroot="/",
        # The image is amd64, so the native gcc already provides x86_64-linux-gnu-gcc.
        cross_packages=(),
    ),
    ("arm64", "glibc"): Target(
        arch="arm64",
        triple="aarch64-linux-gnu",
        libc="glibc",
        deb_arch="arm64",
        cmake_processor="aarch64",
        elf_machine=EM_AARCH64,
        elf_class=2,
        qemu="qemu-aarch64-static",
        sysroot="/usr/aarch64-linux-gnu",
        cross_packages=("gcc-aarch64-linux-gnu", "g++-aarch64-linux-gnu",
                        "binutils-aarch64-linux-gnu", "libc6-dev-arm64-cross"),
    ),
    ("riscv64", "glibc"): Target(
        arch="riscv64",
        triple="riscv64-linux-gnu",
        libc="glibc",
        deb_arch="riscv64",
        cmake_processor="riscv64",
        elf_machine=EM_RISCV,
        elf_class=2,
        qemu="qemu-riscv64-static",
        sysroot="/usr/riscv64-linux-gnu",
        cross_packages=("gcc-riscv64-linux-gnu", "g++-riscv64-linux-gnu",
                        "binutils-riscv64-linux-gnu", "libc6-dev-riscv64-cross"),
    ),
}


def resolve(arch: str, libc: str = "glibc") -> Target:
    key = (ARCH_ALIASES.get(arch.lower(), arch.lower()), libc.lower())
    try:
        return TARGETS[key]
    except KeyError:
        supported = ", ".join(f"{a}/{l}" for a, l in TARGETS)
        raise ValueError(f"unsupported target {arch}/{libc}; supported: {supported}") from None
