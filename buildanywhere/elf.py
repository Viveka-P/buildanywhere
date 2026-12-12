"""Minimal ELF header parsing to verify a binary's target."""

from __future__ import annotations

import struct
from dataclasses import dataclass

MACHINE_NAMES = {3: "x86", 40: "arm", 62: "x86_64", 183: "aarch64", 243: "riscv"}
TYPE_NAMES = {1: "relocatable", 2: "executable", 3: "shared object (or PIE)", 4: "core"}


@dataclass
class ElfHeader:
    elf_class: int   # 1 = 32-bit, 2 = 64-bit
    little_endian: bool
    osabi: int
    elf_type: int
    machine: int

    @property
    def machine_name(self) -> str:
        return MACHINE_NAMES.get(self.machine, f"unknown({self.machine})")

    def describe(self) -> str:
        bits = {1: "32-bit", 2: "64-bit"}.get(self.elf_class, "?")
        endian = "LSB" if self.little_endian else "MSB"
        kind = TYPE_NAMES.get(self.elf_type, f"type {self.elf_type}")
        return f"ELF {bits} {endian} {kind}, machine {self.machine_name}"


def parse_header(data: bytes) -> ElfHeader | None:
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    elf_class, data_enc, _ver, osabi = data[4], data[5], data[6], data[7]
    if data_enc not in (1, 2):
        return None
    fmt = "<HH" if data_enc == 1 else ">HH"
    elf_type, machine = struct.unpack(fmt, data[16:20])
    return ElfHeader(elf_class, data_enc == 1, osabi, elf_type, machine)
