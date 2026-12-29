#!/usr/bin/env bash
# Run from the trusted Relay checkout. Only managed mode owns a station.
set -euo pipefail
cd "$(dirname "$0")"
relay=(docker compose -f compose.yaml -f compose.headless.yaml)
case "${RELAY_HEADLESS_MODE:-}" in
  external)
    : "${HEADLESS_URL:?Set the external station HTTPS URL}"
    : "${HEADLESS_TOKEN:?Set the station API token}"
    exec "${relay[@]}" up -d --build --wait
    ;;
  managed)
    : "${HEADLESS_DIR:?Set the trusted local QSO One Headless checkout}"
    : "${ANDROID_IMAGE:?Set the local clean Android image}"
    HEADLESS_DIR=$(realpath "$HEADLESS_DIR")
    test -f "$HEADLESS_DIR/guest_manager.py" && test -f "$HEADLESS_DIR/start.sh" || exit 1
    export HEADLESS_TOKEN="${HEADLESS_TOKEN:-$(python3 -c 'import secrets; print(secrets.token_hex(32))')}"
    export HEADLESS_URL=http://relay-station-backend-1:8787
    relay+=(-f compose.managed.yaml)
    ;;
  *) echo "Choose managed or external" >&2; exit 2 ;;
esac
exec 9>/run/lock/hamnet-relay-station.lock
flock -n 9 || { echo "Relay station launcher already active" >&2; exit 1; }
# Single fixed host socket and VM name. Never adopt a standalone installation.
existing=$(docker ps -aq --filter label=com.docker.compose.project=relay-station)
if [[ -S /run/qso-one-headless/guest.sock ]] ||
   [[ -n "$existing" ]]; then
    echo "An existing station or stale deployment needs attention. See HEADLESS.md." >&2
    exit 1
fi
manager=
gateway_started=
cleanup() {
    trap - EXIT INT TERM
    if [[ -n "$gateway_started" ]]; then "${relay[@]}" down || true; fi
    if [[ -n "$manager" ]]; then
        kill -TERM "$manager" 2>/dev/null || true
        wait "$manager" || true
    fi
    (cd "$HEADLESS_DIR" && docker compose -p relay-station down) || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
(
    cd "$HEADLESS_DIR"
    export COMPOSE_PROJECT_NAME=relay-station
    unset COMPOSE_FILE
    exec bash start.sh
) &
manager=$!
for i in {1..300}; do
    kill -0 "$manager" || { wait "$manager"; exit 1; }
    if [[ -S /run/qso-one-headless/guest.sock ]]; then
        # The manager creates its socket after the Compose health checks.
        gateway_started=1
        "${relay[@]}" up -d --build --wait
        wait "$manager"
        exit 0
    fi
    sleep 1
done
echo "Station startup timed out" >&2
exit 1
