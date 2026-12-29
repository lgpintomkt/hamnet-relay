#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -n "${RELAY_HEADLESS_MODE:-}" ]]; then exec bash headless-start.sh; fi
: "${ANDROID_IMAGE:?Set ANDROID_IMAGE to a local, clean, bootable Cuttlefish image}"
docker image inspect "$ANDROID_IMAGE" >/dev/null
test -c /dev/kvm && test -c /dev/net/tun || { echo "KVM and TUN required" >&2; exit 1; }
install -d -m 0755 /run/hamnet-relay
export CVD_ID="${CVD_ID:-cvd_1-1-1}"
docker compose up -d --build --force-recreate --wait
exec python3 guest_manager.py
