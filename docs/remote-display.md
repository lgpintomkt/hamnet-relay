# Testing the remote display on WSL

This experiment uses the station bridge's existing Cuttlefish WebRTC video
track. The bridge samples it on demand, scales it and sends a JPEG over
loopback. Relay forwards changed pictures over the approved screen socket.
The operator browser already decodes image blobs. No extra ports, remote
signaling, GPU drivers, guest image build or client installation are needed.

The RF link still carries individual images. This is not H.264 streaming.
The guest resolution and touch coordinates stay unchanged. Decoding video
and encoding JPEG in Chromium may add CPU load. Measure before deploying.

## Select a profile

Start with a test station or a maintenance window. The normal WSL launch
recreates services and interrupts an active session. Use your existing
configuration and substitute the same HAMNET IP and optional hostname as
usual. Stop the previous manager using the normal station procedure first.

```bash
sudo RELAY_DISPLAY=balanced RELAY_FAST_UI=1 bash wsl.sh hamnet YOUR_IP YOUR_HOSTNAME
```

| RELAY_DISPLAY | Maximum width | Active sampling ceiling | Target changed JPEG payload |
| --- | ---: | ---: | ---: |
| png (default) | Android width | 1/s | Original PNG behavior |
| economy | 360 px | 4/s | 384 kbit/s |
| balanced | 540 px | 10/s | 800 kbit/s |

The targets exclude audio, overhead and PNG fallback. Actual rates depend on
image size, rendering, browser round trips and RF conditions. Each request
waits for the previous picture to be drawn. Input wakes idle polling for
1.5 seconds of active sampling. Only one capture is outstanding per session.
Late replies cannot satisfy a new request. The station uses PNG while video
is unavailable. A failed JPEG request has a 350 ms deadline and a three-second
retry delay. A stalled video track also triggers fallback.

RELAY_FAST_UI=1 independently disables window, transition and animator scales
in each disposable remote guest after onboarding. Leave it at 0 to isolate
the display change. Local direct WebRTC sessions retain their original settings.

## Compare with the baseline

1. Start with png and RELAY_FAST_UI=0. Use the same operator and RF link for
   each run. Record 30 seconds idle and 30 seconds of taps, typing and scrolling.
2. With automatic audio, open http://localhost:9443/bridge.html on the station.
   Check the source, last capture time, sent frames, samples, bytes and misses.
   The local /audio-status JSON includes display counters and inbound video
   statistics under levels. Counters reset per session. Divide the change in
   sent frames by elapsed seconds to estimate delivered FPS. Capture time alone
   excludes network delay and browser rendering.
3. Repeat with balanced, keeping FAST UI off initially. Confirm jpeg appears
   after the bridge connects. Persistent png means the fast path is unavailable.
   Compare docker stats, audio continuity, text readability, edge taps and
   actual tap-to-visible response. Test PTT release, tab hiding, disconnection
   and guest isolation in a controlled test session. Try economy on constrained RF.
4. If audio degrades, input is inaccurate or CPU load rises excessively, revert.
   Relaunch with RELAY_DISPLAY=png RELAY_FAST_UI=0 in the same command.
   To remove the entire patch, stop the test deployment and revert its commit.

## Automated checks

Run python3 -m unittest and node --test tests/bridge-display.cjs at the
repository root. These use simulated guests and browser APIs. Live Cuttlefish
video negotiation, Chromium playback and RF performance require a station test.
