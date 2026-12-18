#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
docker compose ps
test -S /run/hamnet-relay/guest.sock || { echo "Guest manager offline"; exit 1; }
curl --max-time 5 -fsS http://127.0.0.1:9443/status
echo
docker ps -a --filter label=org.hamnet-relay.disposable=true
