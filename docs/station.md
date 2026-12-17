# Run a disposable station

For an Ubuntu WSL host with hamnet-cuttlefish:local and a separate QSO One APK, follow the [WSL build and test guide](wsl.md) instead of the generic image setup below.

Use a dedicated Linux Docker host with KVM, TUN, Compose v2 and Python 3.11+. Keep the existing relay-android container separate. This configuration replaces the old Relay Compose services when started. Schedule downtime and stop any previous Relay frontend first.

## Prepare a clean image

Supply a trusted local Docker image whose default entrypoint boots exactly one Cuttlefish device and stays running. Use a pristine Android build with QSO One preinstalled and signed out. Never commit an operator's used container as the baseline. Verify the source image and inspect it for accounts, tokens, saved files, snapshots, shared mounts and startup scripts that restore remote backups. The repository does not include Cuttlefish or the proprietary APK.

The image must work with /dev/kvm, /dev/net/tun and NET_ADMIN in the backend network namespace. Its startup must tolerate a previous guest's network configuration and initialize any required TAP interfaces. Use internal loopback for ADB on port 5037, serial 127.0.0.1:6520 and Cuttlefish HTTPS on port 1443. The manager runs /android/bin/adb and cvd fleet inside the container. Configure a stable WebRTC device ID matching CVD_ID. Confirm the image cold boots in under 180 seconds. Missing packages, wrong device IDs and failed boots must be fixed in the baseline.

For local commissioning, from the checkout run the following in the foreground with your actual image and device ID.

```bash
sudo ANDROID_IMAGE=station-clean:v1 CVD_ID=cvd_1-1-1 bash start.sh
```

Open http://localhost:9443. The manager resolves the local image to an immutable ID at startup. Each accepted WebSocket gets a new container writable layer and fresh anonymous volumes. No guest data directories are mounted. Closing the lease triggers docker rm -fv. The manager serializes requests and retries removal before provisioning another guest. Never run two managers for this project. After a manual stop, run both commands below, including after an interrupted test.

```bash
sudo python3 guest_manager.py --cleanup
sudo docker compose down
```

## HAMNET deployment

1. Install a root-owned checkout at /opt/hamnet-relay. Keep the host, Docker bridge, ADB, Cuttlefish UI and port 9443 inaccessible to remote clients. Restrict ingress to authorized WireGuard peers. Check local network rules for this use and keep QSO One's Internet egress on the station.
2. Adapt [the host nginx example](../deploy/https.conf.example) to your tunnel address and hostname. Supply a browser-trusted server certificate and a dedicated operator CA. Install a client certificate on each authorized device. Validate with nginx -t before reloading. Test that clients without a certificate cannot open the app or WebSocket.
3. For direct WebRTC, route the negotiated media addresses through the tunnel. If publishing Docker ports, copy [the example](../deploy/media.yaml.example) to compose.override.yaml and match the actual Cuttlefish media range, protocols and advertised ICE address. Publishing ports alone does not rewrite candidates. Restrict forwarded Docker traffic as well as host traffic. Never expose the signaling or debugging ports.
4. Create root-owned /etc/hamnet-relay.env with the actual station settings. Use this file for systemd, avoiding conflicting Compose .env settings.

```ini
ANDROID_IMAGE=station-clean:v1
CVD_ID=cvd_1-1-1
PUBLIC_ORIGIN=https://relay.example.org
```

5. Install and start the supervisor.

```bash
sudo install -m 0644 deploy/hamnet-relay.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now hamnet-relay
sudo journalctl -u hamnet-relay -n 50
sudo bash diagnose.sh
```

Stop with sudo systemctl stop hamnet-relay. The stop hook removes the managed guest and takes down Relay. A host or manager crash can delay removal until restart. Check for an orphan before reopening access.

## Acceptance test before sharing

- Connect through the authenticated tunnel. Verify video, touch, audio and microphone. Confirm a second tab reports busy without interrupting the first.
- While connected, run the following on the host. Record the container ID and Android boot ID. Use a test account only.

```bash
sudo docker inspect -f '{{.Id}}' hamnet-relay-disposable
sudo docker exec hamnet-relay-disposable /android/bin/adb -s 127.0.0.1:6520 shell cat /proc/sys/kernel/random/boot_id
sudo docker exec hamnet-relay-disposable /android/bin/adb -s 127.0.0.1:6520 shell touch /sdcard/relay-marker
```

- Disconnect and confirm the container disappears with sudo bash diagnose.sh. Reconnect and verify both IDs changed, QSO One asks for sign-in and the command below reports a missing file. Repeat after page reload, cancellation during boot and dropped connectivity. Allow time for WebSocket heartbeat expiry.

```bash
sudo docker exec hamnet-relay-disposable /android/bin/adb -s 127.0.0.1:6520 shell ls /sdcard/relay-marker
```

- Test an unavailable image or incorrect device ID on a staging station. No old screen should appear. If boot fails, inspect the systemd journal and check the image contract. If only video fails, check ICE routing and firewall rules.
