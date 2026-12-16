#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
android="${ANDROID_CONTAINER:-relay-android}"
if ! docker info >/dev/null 2>&1; then
    echo "Run sudo bash start.sh in Ubuntu with Docker running." >&2; exit 1
fi
if [[ "$(docker inspect -f '{{.State.Running}}' "$android" 2>/dev/null || true)" != true ]]; then
    echo "Start your existing $android container and Android instance first." >&2; exit 1
fi
docker exec "$android" /android/bin/adb connect 127.0.0.1:6520
adb=(docker exec "$android" /android/bin/adb -s 127.0.0.1:6520)
if ! "${adb[@]}" shell pm path com.qsoone.qso_one | grep -q '^package:'; then
    echo "QSO One was not found. Check the existing Cuttlefish device." >&2; exit 1
fi
if [[ -z "${CVD_ID:-}" ]]; then
    fleet=$(docker exec "$android" cvd fleet)
    CVD_ID=$(printf '%s\n' "$fleet" | sed -nE 's/.*"webrtc_device_id"[[:space:]]*:[[:space:]]*"([a-zA-Z0-9_-]+)".*/\1/p')
    if [[ ! "$CVD_ID" =~ ^[a-zA-Z0-9_-]+$ ]];then echo "Set CVD_ID for a single Android instance." >&2; exit 1;fi
    export CVD_ID
fi
echo "Connecting to $android • $CVD_ID"
docker compose up -d --build --force-recreate --wait
echo "Open http://localhost:9443 in Chrome or Edge. Close the original Cuttlefish tab first."
