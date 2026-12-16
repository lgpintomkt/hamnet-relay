# Station setup

The original test platform was Ubuntu in WSL2 on Windows 11 with working KVM. Run the scripts in the Linux distribution that owns the Android container.

## Verify the guest

Use the [Cuttlefish setup guide](https://source.android.com/docs/devices/cuttlefish/get-started) for Android prerequisites. Relay expects a containerized station. Check the original client before testing Relay.

```bash
sudo docker exec relay-android cvd fleet
sudo docker exec relay-android /android/bin/adb devices
sudo docker exec relay-android /android/bin/adb -s 127.0.0.1:6520 shell pm path com.qsoone.qso_one
```

| Setting | Default | Purpose |
| --- | --- | --- |
| `ANDROID_CONTAINER` | `relay-android` | Existing Docker network namespace |
| `CVD_ID` | Detected by `start.sh` | WebRTC device ID reported by `cvd fleet` |
| ADB server | `127.0.0.1:5037` | ADB inside the Android container |
| ADB serial | `127.0.0.1:6520` | Android device controlled by Relay |
| Cuttlefish HTTPS | `127.0.0.1:1443` | Internal signaling endpoint |
| Relay HTTP | `127.0.0.1:9443` | Published on the host loopback interface |

Use a single guest. The selected WebRTC device must correspond to the ADB serial. Changing the ID alone will not change the ADB target. The ADB serial and internal endpoints are fixed in the Python code.

To override the container name or device ID, supply the relevant variables to the script. For example, run `sudo ANDROID_CONTAINER=relay-android CVD_ID=cvd_1-1-1 bash start.sh`.

The script reconnects the existing ADB device, checks the package and reads the device ID from cvd fleet. Compose builds two services. The first build requires Internet access. Python and its dependencies stay in Docker. No Docker socket is mounted. If the Android container is recreated, rerun the script.

## What to expect

Relay wakes Android, opens com.qsoone.qso_one/.MainActivity and tries to continue past recognized English welcome and update prompts. QSO One supplies the actual sign-in screen. If a button is not recognized or Android requests permission, tap it yourself. If already signed in, the existing session can resume. Relay never enters credentials. The onboarding helper briefly inspects Android UI metadata using a temporary file inside Android, removes it on shell exit and skips forms with password or text entry fields.

The loading screen clears once the video starts and the input channel opens. Click or tap the video to control Android. Use the Android on-screen keyboard or a physical keyboard with the video focused. Choose Enable audio if playback is blocked. Click Mic off once to share the microphone and again to stop sharing. Accept the browser permission prompt. Use QSO One's own PTT to transmit. Hiding the tab stops the microphone. Disconnect ends the web connection and leaves Android running.

**One trusted user only.** Disconnecting does not sign you out of QSO One or erase Android data. Sign out inside QSO One before handing the machine to another person. This is a remote Android screen with access to the device, without kiosk enforcement or user authentication. The one-tab limit applies only to this Relay backend. Do not publish this prototype to other users.

## Troubleshooting

Run these from the repository root. The tests use simulated Android and signaling endpoints.

```bash
sudo bash diagnose.sh
sudo docker compose logs --tail=50 backend browser
sudo docker compose exec backend python -m unittest -v
```

- ADB unavailable or offline — run `sudo docker exec relay-android /android/bin/adb connect 127.0.0.1:6520`, then rerun start.sh. It expects one running guest with the existing ADB server on container loopback port 5037.
- Device lookup fails — check `sudo docker exec relay-android cvd fleet`. For the original device run `sudo CVD_ID=cvd_1-1-1 bash start.sh`.
- Station in use — close other Relay windows and retry. A broken connection can take a minute to expire.
- No video — verify the original Cuttlefish client at https://localhost:1443/devices/cvd_1-1-1/files/client.html still works, then close it. Check the existing Cuttlefish media port mappings and firewall. The browser connects to Cuttlefish directly over WebRTC. HTTP success alone does not confirm media connectivity.
- No sound — enable audio, check volume and Android microphone permissions, and allow microphone access for the new localhost site. Browser overrides for the original Cuttlefish UI are unnecessary here.
- Stop the two Relay services with `sudo docker compose down`. This leaves relay-android intact.

## Deployment notes

The browser connects to nginx on 127.0.0.1 port 9443. nginx forwards HTTP and WebSocket traffic over a Unix socket to the Python aiohttp backend. That process shares the existing Android container's network namespace. It accepts the local Cuttlefish self-signed certificate only for its internal loopback connection on port 1443. The service worker caches static assets only. The PWA sends media and most input directly over WebRTC. The backend also accepts a limited set of navigation and pointer commands over the session WebSocket. The browser does not use a public STUN or TURN service.

For a future HAMNET deployment, configure WireGuard outside Relay. Add a trusted HTTPS reverse proxy with WebSocket support, preserve Host, set PUBLIC_ORIGIN to the exact HTTPS origin without a trailing slash and make the negotiated WebRTC addresses reachable through the tunnel. PUBLIC_ORIGIN alone does not expose a server, set up TLS or enforce VPN routing. Add authentication, isolated disposable Android sessions and session cleanup before sharing access.
