#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export ANDROID_IMAGE=hamnet-relay-clean:wsl
export COMPOSE_FILE=compose.yaml:deploy/wsl/media.yaml
export CVD_ID=cvd_1-1-1
if [[ -n ${SUDO_USER:-} ]]; then operator_home=$(getent passwd "$SUDO_USER" | cut -d: -f6); fi
export RELAY_APK="${RELAY_APK:-${operator_home:-$HOME}/hamnet-relay/apk/qsoone.apk}"
case "${1:-}" in
  build)
    docker image inspect hamnet-cuttlefish:local >/dev/null
    docker build -t "$ANDROID_IMAGE" --build-arg ANDROID_BUILD="${ANDROID_BUILD:-aosp-android-latest-release/aosp_cf_x86_64_only_phone-userdebug}" deploy/wsl
    ;;
  start)
    [[ -s "$RELAY_APK" ]] || { echo "Missing QSO One APK at $RELAY_APK" >&2; exit 1; }
    for dev in kvm net/tun vhost-net vhost-vsock; do
        [[ -c /dev/$dev ]] || { echo "Missing /dev/$dev" >&2; exit 1; }
    done
    [[ $(docker image inspect -f '{{index .Config.Labels "org.hamnet-relay.wsl"}}' "$ANDROID_IMAGE") == 1 ]]
    if [[ $(docker inspect -f '{{.State.Running}}' relay-android 2>/dev/null || true) == true ]]; then
        echo "Stop relay-android first to free the station ports." >&2; exit 1
    fi
    exec bash start.sh
    ;;
  stop)
    python3 guest_manager.py --cleanup
    docker compose down
    ;;
  *) echo "Use sudo bash wsl.sh build, start or stop" >&2; exit 2 ;;
esac
