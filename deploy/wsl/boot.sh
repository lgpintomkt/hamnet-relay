#!/bin/bash
set -euo pipefail
# All Android writes go into this container's disposable filesystem.
# Preserve the orchestration image's system services and its cvd executable.
echo services > /run/relay-step
/root/run_services.sh &
services=$!
for i in {1..60}; do
    kill -0 "$services"
    if (echo >/dev/tcp/127.0.0.1/1443) 2>/dev/null; then break; fi
    sleep 1
done
echo create > /run/relay-step
cvd create --host_path=/relay-base --product_path=/relay-base --start_webrtc=true --report_anonymous_usage_stats=n
echo android > /run/relay-step
adb=/relay-base/bin/adb
serial=127.0.0.1:6520
for i in {1..120}; do
    "$adb" connect "$serial" >/dev/null 2>&1 || true
    if [[ $("$adb" -s "$serial" shell getprop sys.boot_completed 2>/dev/null) == 1 ]]; then
        echo install > /run/relay-step
        "$adb" -s "$serial" install /relay.apk
        "$adb" -s "$serial" shell pm path com.qsoone.qso_one | grep -q '^package:'
        # Only the disposable guest. The browser asks the operator separately.
        "$adb" -s "$serial" shell pm grant com.qsoone.qso_one android.permission.RECORD_AUDIO ||
            echo "QSO One may need microphone permission in Android" >&2
        echo ready > /run/relay-step
        touch /run/relay-installed
        wait "$services"
        exit 1
    fi
    sleep 1
done
exit 1
