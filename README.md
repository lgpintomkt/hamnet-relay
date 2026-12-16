# HAMNET Relay

![HAMNET-HOIP Bridge banner](docs/hamnet-relay-banner.png)

**An installable web client for a remote QSO One station.** Open Relay in a browser to see the Android display, operate QSO One with touch or a keyboard, and send microphone audio to the station.

The goal is to let an operator reach the station over HAMNET RF while the server provides QSO One's Internet connection. The operator manages WireGuard and routing outside Relay.

> [!IMPORTANT]
> This first release is a single-user prototype bound to localhost. It has no operator authentication or session wipe. Anyone controlling the guest can access other Android apps and any accounts left signed in. See [security notes](SECURITY.md) before changing network access.

<p align="center">
  <img src="docs/loading.png" width="640" alt="Relay preparing the QSO One screen">
</p>

## Quick start

Relay connects to an **existing Android Cuttlefish guest**. It does not create the virtual device. Before starting, check that you have

- A Linux host with KVM, Docker Engine and Docker Compose v2.
- A running container named `relay-android` with working ADB and [Cuttlefish WebRTC](https://source.android.com/docs/devices/cuttlefish/webrtc).
- [QSO One](https://qso1.net/download) installed inside that guest with outbound connectivity.
- A browser on the host that supports WebRTC and microphone access.

Check the [station requirements](docs/station.md) if you use a different container name or need to verify the ports. Close the original Cuttlefish browser tab and run this from the repository root.

```bash
sudo bash start.sh
```

Open [http://localhost:9443](http://localhost:9443). Relay checks Android, starts QSO One and waits for video and input. Sign in inside QSO One. To install Relay, choose **Install app** when your browser offers it. Keep the station running while you use the installed app.

| To | In Relay |
| --- | --- |
| Navigate | Click, tap or drag on the display. Click the display before typing. |
| Listen | Choose **Enable audio** if the browser blocks automatic playback. |
| Share audio | Select **Mic off** and grant permission. Use QSO One's own PTT to talk. |
| Stop sharing | Select **Mic on** or hide the tab. |
| Finish | Sign out in QSO One, then select **Disconnect**. Android keeps running. |

Stop the two Relay services with `sudo docker compose down`. The external Android container is left running.

## How it works

```mermaid
flowchart TD
    P[Browser PWA] <-->|HTTP and WebSocket| N[nginx on localhost]
    N <-->|Unix socket| B[Python aiohttp backend]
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

Run the test suite inside the running backend with `sudo docker compose exec backend python -m unittest -v`. The tests cover access checks, session exclusivity, onboarding, navigation, touch mapping and the ADB wire protocol. They use simulated peers. Verify audio, video and input with a real guest separately.

## License

HAMNET Relay is an independent project licensed under [AGPL-3.0-only](LICENSE). QSO One is proprietary and distributed separately. This repository includes no APK, Android image, VPN profile or account credentials.
