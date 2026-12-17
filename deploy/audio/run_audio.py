"""Supervise one local Chromium audio page. Never navigate to an operator URL."""
import json
import subprocess
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:9443"
local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def state():
    try:
        with local.open(BASE + "/audio-status", timeout=2) as res:
            data = json.load(res)
        return data["phase"] if data.get("automatic") and data.get("online") else None
    except (OSError, ValueError, KeyError):
        return None


def main():
    if sys.argv[1:] == ["check"]:
        return int(not state())
    # No microphone or speaker device is attached. The audio source is a
    # MediaStreamDestination fed by the approved operator's WebSocket.
    cmd = ["chromium", "--headless=new", "--no-sandbox", "--disable-gpu",
           "--no-first-run", "--disable-background-networking", "--disable-extensions",
           "--disable-sync", "--disable-breakpad", "--disable-background-timer-throttling",
           "--disable-renderer-backgrounding", "--autoplay-policy=no-user-gesture-required",
           "--user-data-dir=/tmp/relay-chromium", BASE + "/bridge.html#automatic"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    previous = None
    last = time.monotonic()
    try:
        while proc.poll() is None:
            phase = state()
            if phase:
                last = time.monotonic()
            if phase != previous:
                print("Station audio", phase or "offline")
                previous = phase
            if time.monotonic() - last > 25:
                print("No bridge heartbeat. Restarting audio worker.")
                break
            time.sleep(2)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
    return 1


if __name__ == "__main__":
    sys.exit(main())
