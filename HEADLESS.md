# Using QSO One Headless with HAMNET Relay

Relay chooses who starts the station. Both options use the same station
API and keep the API token in the Relay backend. The browser continues to
use Relay's session and voice WebSockets. The station handles Android,
Cuttlefish signaling, frame generation and audio conversion.

These experimental instructions target the Linux Compose launcher on
feat/mvp and the corresponding [Headless branch](https://github.com/lgpintomkt/qso-one-headless/tree/feat/mvp).
Use Compose v2 with support for the !override YAML tag. Stop existing Relay
deployments before testing. The same gateway project and ports are used.
Leaving RELAY_HEADLESS_MODE unset keeps the original startup path.

## External station

Start a separate Headless server and place an authenticated HTTPS reverse
proxy in front of its loopback API. Preserve Authorization, support
WebSocket upgrades and allow long connections. Use a certificate trusted
inside the Relay container. Set HEADLESS_TOKEN in the gateway environment
to the station's shared secret using a protected configuration source.

```bash
export RELAY_HEADLESS_MODE=external
export HEADLESS_URL=https://station.example.org
export RELAY_DISPLAY=balanced
bash start.sh
```

Relay starts only the gateway containers. No Android image, guest
manager, KVM or TUN is required on the gateway. The URL must be reachable
from inside the backend container. External shutdown leaves the station
running. Use the same environment and run the following command.

```bash
docker compose -f compose.yaml -f compose.headless.yaml down
```

## Managed station

Use a dedicated Linux station host with the prerequisites in the
[Headless setup](https://github.com/lgpintomkt/qso-one-headless/blob/feat/mvp/README.md).
Place a trusted, root-owned checkout on the host. The launcher executes
its start script as the invoking user. Set an absolute path and supply
the prebuilt clean Android image. No clone or APK download is performed.

```bash
sudo RELAY_HEADLESS_MODE=managed HEADLESS_DIR=/opt/qso-one-headless \
  ANDROID_IMAGE=station-clean:v1 RELAY_DISPLAY=balanced bash start.sh
```

Relay generates a station token unless one was supplied. It starts the
separate relay-station Compose project and manager, joins the Relay backend
to that project's default network, and starts the gateway. Keep the launcher
in the foreground. Ctrl+C stops both projects. One station per host is
supported. If startup reports an existing socket or deployment, first
check for a running manager. Use the existing installation's shutdown
procedure before cleaning up a stale socket with guest_manager.py --cleanup.
Never run cleanup against an active station.

## Operator access

- Open http://localhost:9443 for the local direct WebRTC path. The browser
  must be able to reach the station's negotiated ICE addresses.
- For the remote PWA path, set HAMNET_ORIGIN to your assigned HTTP HAMNET
  origin before starting Relay. Pass it through sudo in managed mode.
  The gateway publishes the tunnel listener on 127.0.0.1:9444. Use the
  existing trusted HAMNET tunnel or reverse proxy with the original Host
  and WebSocket upgrade headers. Keep the local admin port private.
- The basic tunnel configuration uses owner approval. For a displayed
  approval code, run `docker compose exec backend python station.py approve CODE`.
  Existing registration and OTP checks still run first when configured.
- The remote path uses JPEG or PNG and 8 kHz Relay audio over WebSockets.
  Set RELAY_DISPLAY to png, economy, balanced, fast or turbo. No public
  station media ports are needed for this path.

## Scope and commissioning

Both modes allocate disposable sessions. Saved disks and browser session
resumption are disabled on this provider. Disconnecting releases the lease.
Existing WSL and custom deployment scripts have not been migrated. This
launcher does not provision persistent registration, OTP or enrollment
storage. SIP, IVR and radio PTT automation are not included.

Test operator rejection before approval, two simultaneous clients, screen
updates, touch, keyboard, audio in both directions and hangup cleanup on
an isolated station. Stop the gateway during boot and check guest expiry.
Verify external shutdown leaves its station intact and managed shutdown
removes the guest. Direct signal success alone does not establish audio.
