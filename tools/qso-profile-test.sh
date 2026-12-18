#!/usr/bin/env bash
# Local Android backup/restore experiment. Only for the owner's disposable WSL test guest.
set -euo pipefail
pkg=com.qsoone.qso_one
name=hamnet-relay-disposable
fail() { echo "$*" >&2; exit 1; }
[[ -t 0 ]] || fail "An interactive terminal is required."
cid=$(docker inspect -f '{{.Id}}' "$name")
[[ $cid =~ ^[0-9a-f]{64}$ ]] || fail "No disposable guest."
# Never look up the container by name again, even if a different operator connects.
[[ $(docker inspect -f '{{index .Config.Labels "org.hamnet-relay.disposable"}}' "$cid") == true ]] ||
    fail "Unexpected container. Stopping."
docker exec "$cid" test -s /relay.apk || fail "WSL APK mount missing."
adb() { timeout 120 docker exec "$cid" /relay-base/bin/adb -s 127.0.0.1:6520 "$@"; }
android() { adb shell "$@" | tr -d '\r'; }
local_only() {
    local list
    list=$(android bmgr list transports)
    [[ $(echo "$list" | awk 'NF {n++} END {print n}') == 1 ]] &&
        grep -Eq '^[[:space:]]*\*[[:space:]]+com\.android\.localtransport/\.LocalTransport[[:space:]]*$' <<<"$list" ||
        fail "Expected only the selected Android LocalTransport. Stopping."
}
local_only
[[ $(android bmgr enabled) == *"currently disabled"* ]] || fail "Use a fresh guest with backup disabled."
[[ $(android pm path "$pkg") == package:* ]] || fail "QSO One is missing."
echo "Only use your own isolated test session. Stay connected. Do not transmit."
echo "Sign in, set a recognizable local preference, then disconnect radio networks."
echo "The test backs up QSO One inside this guest. No backup is exported."
read -r -p "Type TEST to proceed or press Enter to cancel: " consent
[[ $consent == TEST ]] || exit 0
cleanup() {
    android bmgr enable false >/dev/null || echo "Disconnect to discard the test guest." >&2
}
trap cleanup EXIT
android input keyevent KEYCODE_HOME
android bmgr enable true >/dev/null
local_only
result=$(android bmgr backupnow "$pkg")
if ! grep -Fq "Package $pkg with result: Success" <<<"$result"; then
    echo "Backup not confirmed. No uninstall performed."
    grep -F "Package $pkg with result:" <<<"$result" || true
    exit 1
fi
echo "Android reports local backup success. This alone does not confirm login recovery."
echo "Optional restore test UNINSTALLS QSO One and clears this guest's app data."
echo "Restore may fail. Only proceed with disposable test data you can lose."
read -r -p "Type REINSTALL to test automatic restore or press Enter to skip: " confirm
if [[ $confirm != REINSTALL ]]; then
    android am start -W -n "$pkg/.MainActivity" >/dev/null
    exit 0
fi
local_only
[[ $(android settings get secure backup_auto_restore) != 0 ]] ||
    fail "Automatic restore disabled. No uninstall performed."
android pm uninstall --user 0 "$pkg" | grep -Fx 'Success' || fail "Uninstall failed."
adb install /relay.apk || fail "Installation failed. Disconnect to get a new guest."
android pm grant "$pkg" android.permission.RECORD_AUDIO ||
    echo "You may need to grant microphone permission again."
android am start -W -n "$pkg/.MainActivity" >/dev/null
echo "Check the screen. Did the account remain signed in? Did your preference return?"
echo "Disconnect after testing to destroy this guest and its local backup."
