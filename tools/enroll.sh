#!/usr/bin/env bash
# Run in WSL from a private directory. Only communicate with the running backend.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
backend() {
    docker compose -f "$root/compose.yaml" exec -T backend python -m enrollment "$@"
}
case "${1:-}" in
  issue)
    [[ $# == 3 && $2 =~ ^[0-9a-f]{16}$ ]] || { echo "issue BROWSER_REF CALLSIGN" >&2; exit 2; }
    file="WebDV-$2.html"
    [[ ! -e $file ]] || { echo "Move the existing file before reissuing." >&2; exit 1; }
    tmp=$(mktemp ./.webdv-XXXXXXXX)
    trap 'rm -f -- "$tmp"' EXIT
    backend issue "$2" "$3" >"$tmp"
    mv -- "$tmp" "$file"
    sha256sum "$file"
    echo "Send via normal Internet only. Verify this hash separately with the operator."
    ;;
  import)
    [[ $# == 4 && $2 =~ ^[0-9a-f]{16}$ && $4 =~ ^[0-9A-Fa-f]{32}$ ]] ||
        { echo "import BROWSER_REF FILE.webdv FINGERPRINT" >&2; exit 2; }
    backend import "$2" "$4" <"$3"
    ;;
  *) echo "Use issue BROWSER_REF CALLSIGN or import BROWSER_REF FILE.webdv FINGERPRINT" >&2; exit 2 ;;
esac
