#!/bin/bash
# Optional x86_64 Ubuntu 22.04 build prerequisites. Verify before extracting.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p runtime-cache/jammy
cd runtime-cache/jammy
url=https://archive.ubuntu.com/ubuntu/pool/main
curl -fsSL "$url/g/glib2.0/libglib2.0-0_2.72.1-1_amd64.deb" -o glib.deb
curl -fsSL "$url/p/pkg-config/pkg-config_0.29.2-1ubuntu3_amd64.deb" -o pkg.deb
