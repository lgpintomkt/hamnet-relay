# HAMNET Relay

![HAMNET-HOIP Bridge banner](docs/hamnet-relay-banner.png)

**An installable web client for a remote QSO One station.** Open Relay in a browser to see the Android display, operate QSO One with touch or a keyboard, and send microphone audio to the station.

The goal is to let an operator reach the station over HAMNET RF while the server provides QSO One's Internet connection. The operator manages WireGuard and routing outside Relay.

#### Operational Status

This service is currently operational and running on HAMNET at:

**http://cr7cke-2.wg.hamnet.cloud/**

> **Note:** This host is only accessible from within the **HAMNET** network. You must be connected either via a local **RF access point** or an active **HAMNET VPN tunnel** to reach it.

> [!IMPORTANT]
> Each accepted PWA connection starts a disposable Android guest. The station requires a trusted clean image and a host guest manager. Use the [deployment guide](docs/station.md) to configure authenticated HTTPS and test isolation before granting access.

<p align="center">
  <img src="docs/loading.png" width="640" alt="Relay preparing the QSO One screen">
</p>

## Quick start

Follow [station setup](docs/station.md) to prepare a clean, bootable Cuttlefish image with QSO One installed. Start the manager on the Docker host with your local image name and device ID.

```bash
sudo ANDROID_IMAGE=station-clean:v1 CVD_ID=cvd_1-1-1 bash start.sh
```

Open [http://localhost:9443](http://localhost:9443) for local testing. Leave the manager running. Sign in inside QSO One after each cold boot. Refreshing the page starts a new session once the previous connection has ended.

| To | In Relay |
| --- | --- |
| Navigate | Click, tap or drag on the display. Click the display before typing. |
| Listen | Choose **Enable audio** if the browser blocks automatic playback. |
| Share audio | Select **Mic off** and grant permission. Use QSO One's own PTT to talk. |
| Stop sharing | Select **Mic on** or hide the tab. |
| Finish | Sign out in QSO One, then select **Disconnect**. The manager removes the guest. |

Follow the [shutdown instructions](docs/station.md) for your launch method. The manager leaves the old relay-android container alone.

## How it works

```mermaid
flowchart TD
    P[Browser PWA] <-->|HTTP and WebSocket| N[nginx on localhost]
    N <-->|Unix socket| B[Python aiohttp backend]
    B -->|Unix socket| M[Host guest manager]
    M -->|Create and remove| A
    B -->|Launch and navigation via ADB| A[Android guest]
    B <-->|Signaling| C[Cuttlefish]
    P <-->|WebRTC audio, video and input| C
    C <--> A
    A -->|QSO One| S[Upstream services]
```

The Python service checks the guest and coordinates one active session. The browser exchanges media directly with Cuttlefish. A working HTTP status check alone does not establish that the video and audio paths are reachable.

## Development

- [Station setup and troubleshooting](docs/station.md) covers the Docker layout, diagnostic commands and remote deployment requirements.
- [Browser client](web/) contains the PWA, manifest, icons and static asset cache.
- [Session server](station.py) handles WebSocket signaling and input. [Android control](android.py) contains the ADB client and onboarding logic.

Run `python3 -m unittest -v` from the checkout with Python 3.11+ and aiohttp installed. The host manager tests run outside the backend image. The tests cover access checks, session exclusivity, onboarding, navigation, touch mapping and the ADB wire protocol. They use simulated peers. Verify audio, video and input with a real guest separately.

## License

HAMNET Relay is an independent project licensed under [AGPL-3.0-only](LICENSE). QSO One is proprietary and distributed separately. This repository includes no APK, Android image, VPN profile or account credentials.
