# Sandbox image for building aarch64 (arm64) Linux binaries with glibc.
# Cross toolchain, common build systems, binary inspection and QEMU for smoke tests.
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git bash coreutils findutils grep sed gawk file binutils \
      make cmake ninja-build meson autoconf automake libtool pkg-config bison flex gettext \
      gcc g++ \
      gcc-aarch64-linux-gnu g++-aarch64-linux-gnu binutils-aarch64-linux-gnu libc6-dev-arm64-cross \
      qemu-user-static \
 && rm -rf /var/lib/apt/lists/*

# Convenience environment for cross builds; the agent may override any of these.
ENV BA_TRIPLE=aarch64-linux-gnu \
    BA_QEMU=qemu-aarch64-static \
    BA_SYSROOT=/usr/aarch64-linux-gnu \
    QEMU_LD_PREFIX=/usr/aarch64-linux-gnu \
    PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/aarch64-linux-gnu/lib/pkgconfig

RUN useradd --create-home --uid 10001 builder
USER builder
WORKDIR /work/src
