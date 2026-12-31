#!/usr/bin/env bash
# The gateway never starts or stops Android.
set -euo pipefail
cd "$(dirname "$0")"
export HEADLESS_URL="${HEADLESS_URL:-http://127.0.0.1:8787}"
if [[ -z ${HEADLESS_TOKEN:-} ]]; then
    file=${HEADLESS_TOKEN_FILE:-"$HOME/.config/qso-one-headless/token"}
    [[ -r $file ]] || { echo "Set HEADLESS_TOKEN_FILE to the station token file." >&2; exit 1; }
    export HEADLESS_TOKEN="$(<"$file")"
fi
[[ ${#HEADLESS_TOKEN} -ge 32 ]] || { echo "Missing or invalid station token" >&2; exit 1; }
compose=(docker compose -f compose.yaml)
case "$HEADLESS_URL" in
    http://127.0.0.1:8787) compose+=(-f compose.headless.yaml) ;;
    https://*) ;;
    *) echo "Use the local station or an HTTPS station base URL without /v1" >&2; exit 1 ;;
esac
if [[ ${RELAY_WSL_STACK:-} == 1 ]]; then compose=(docker compose); fi
case ${1:-up} in
    up) exec "${compose[@]}" up -d --build --wait ;;
    down) exec "${compose[@]}" down ;;
    *) echo 'Usage: bash start.sh [up|down]' >&2; exit 2 ;;
esac
