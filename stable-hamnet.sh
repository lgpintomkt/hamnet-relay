#!/usr/bin/env bash
# Start a disposable HAMNET session without loading or saving operator profiles.
set -euo pipefail
export RELAY_OVERLAYS=0 RELAY_PROFILES=0
export RELAY_PREWARM=1 RELAY_DISPLAY=turbo RELAY_FAST_UI=1 RELAY_NOTIFICATIONS=1
exec bash "$(dirname "$0")/wsl.sh" hamnet "$@"
