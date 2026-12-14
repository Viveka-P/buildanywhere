# Sandbox image for one buildanywhere target, parameterised by build args.
# Built automatically by `buildanywhere build`; see buildanywhere/targets.py.
#
# The image is always linux/amd64 and cross-compiles to the target. Target
# libraries come from Ubuntu's multiarch archives (archive.ubuntu.com for amd64,
# ports.ubuntu.com for other architectures); those are also the only sources
# install_package can fetch from.
FROM --platform=linux/amd64 ubuntu:24.04

ARG TRIPLE
ARG DEB_ARCH
ARG CROSS_PACKAGES=""
ARG QEMU
ARG SYSROOT
ARG DEBIAN_FRONTEND=noninteractive

COPY setup-apt.sh /usr/local/sbin/setup-apt.sh
RUN sh /usr/local/sbin/setup-apt.sh "$DEB_ARCH" \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git bash coreutils findutils grep sed gawk file binutils \
      make cmake ninja-build meson autoconf automake libtool pkg-config bison flex gettext \
      gcc g++ qemu-user-static \
      $CROSS_PACKAGES \
 && rm -rf /var/lib/apt/lists/*

# Convenience environment for cross builds; the agent may override any of these.
ENV BA_TRIPLE=${TRIPLE} \
    BA_DEB_ARCH=${DEB_ARCH} \
    BA_QEMU=${QEMU} \
    BA_SYSROOT=${SYSROOT} \
    QEMU_LD_PREFIX=${SYSROOT} \
    PKG_CONFIG_LIBDIR=/usr/lib/${TRIPLE}/pkgconfig:/usr/share/pkgconfig

RUN useradd --create-home --uid 10001 builder
USER builder
WORKDIR /work/src
