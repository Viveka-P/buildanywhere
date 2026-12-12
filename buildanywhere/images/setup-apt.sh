#!/bin/sh
# Configure apt for multiarch: amd64 from archive.ubuntu.com, the target
# architecture (if different) from ports.ubuntu.com. Usage: setup-apt.sh DEB_ARCH
set -eu
arch="$1"
src=/etc/apt/sources.list.d/ubuntu.sources
# Pin the stock sources to amd64 so apt does not look for foreign packages there.
grep -q '^Architectures:' "$src" || sed -i 's/^Types: deb$/Types: deb\nArchitectures: amd64/' "$src"
if [ "$arch" != "amd64" ]; then
  dpkg --add-architecture "$arch"
  cat > /etc/apt/sources.list.d/ubuntu-ports.sources <<SRC
Types: deb
URIs: http://ports.ubuntu.com/ubuntu-ports/
Suites: noble noble-updates noble-security
Components: main universe
Architectures: $arch
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
SRC
fi
