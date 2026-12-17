# Commission a disposable WSL station

Use this profile for the local hamnet-cuttlefish:local orchestration image on x86-64 Ubuntu WSL with Docker Engine, Compose v2 and Python 3.11+. The legacy station can stay stopped. Leave its container and ~/hamnet-relay/android/images intact. Run from a separate checkout on the Linux filesystem. Review the scripts before running them with sudo.

## Build once

Keep a trusted QSO One APK at ~/hamnet-relay/apk/qsoone.apk. The following command builds hamnet-relay-clean:wsl from your local orchestration image. It downloads new [Android images and matching host tools](https://github.com/google/android-cuttlefish/blob/main/docs/GettingStarted.md) using the station's Internet connection. Allow space for several gigabytes of downloads, expanded image layers and a running guest. Docker build cache may reuse a previous fetch. To pin a particular upstream build, supply ANDROID_BUILD as a build ID/target pair via sudo.

```bash
df -h ~
sudo bash wsl.sh build
```

The build context excludes your Android files and APK. Every boot uses a new container writable layer. The manager passes through KVM, TUN, vhost-net and vhost-vsock, mounts only the APK read-only and waits for a successful install and the expected device ID. Keep the clean image local. Never replace it with a commit of a running station.

## Local test

Close all Relay tabs and stop the old station first. The next command recreates the relay-pwa Compose services. Keep this terminal open.

```bash
sudo bash wsl.sh start
```

From another Ubuntu terminal in the same checkout run the check with no browsers connected.

```bash
sudo python3 check_wsl.py
```

This requests two leases directly from the manager. It verifies distinct boot IDs, absence of a marker on the second device, and removal after each lease. It does not test the PWA or prove absence of remote account state. At http://localhost:9443 test the actual login screen, touch, audio and microphone. Disconnect, wait for cleanup and reconnect. Verify that sign-in is required again. Repeat after closing the tab and after network loss. Watch the manager terminal for services, create, android, install and ready stages. If a guest exits early, check the installed cvd version, services, device access and launch options. While booting you can inspect progress with sudo docker exec hamnet-relay-disposable cvd fleet. The manager allows 180 seconds per boot.

To stop, close the PWA and press Ctrl+C in the manager terminal, then run:

```bash
sudo bash wsl.sh stop
```

## Network limits

This profile binds the original media port range (15550–15558 TCP and UDP) on loopback. Windows forwarding and browser ICE connectivity must be tested separately. The original Cuttlefish UI and ADB ports are not published. If services cannot start, check port conflicts and the original container's capabilities. The [station guide](station.md) covers authenticated remote access. The generic systemd example does not set the WSL profile's environment. Keep the station private until you configure HTTPS, client authentication, WireGuard routing and media reachability.

For a dedicated HTTP tunnel and supervised test sessions, follow the [HAMNET HTTP guide](hamnet-http.md).
