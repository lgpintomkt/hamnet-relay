# HAMNET Relay 1.4.0 release candidate

This candidate adds incoming VoIP access to a single QSO One station. It is
disabled by default. Keep the existing web deployment running until the
isolated check passes and a station maintenance window is available.

## First check without changing the station

From the Relay feature checkout on a Linux x86-64 Docker host with BuildKit,
run either language test.

```bash
sudo bash wsl.sh voip-test en
sudo bash wsl.sh voip-test pt
```

The build downloads the dependencies and one voice. The disposable test
container has no external network, station volumes, real credentials or
radio access. A local SIP peer challenges registration, calls the gateway,
sends dummy authentication and keypad input, receives phone audio and hangs
up. The test verifies a simulated DMR group 9 request and lock release,
both directly and through a local proxy address. The station and enrollment
are simulated. No live PTT is attempted.

## Prepare the station during maintenance

1. Use matching `feat/voip-gateway` checkouts of Relay and
   [QSO One Headless](https://github.com/lgpintomkt/qso-one-headless/tree/feat/voip-gateway).
   Keep the existing station configuration, token, approvals database and
   login vault. Back up persistent data before the upgrade. Stop the previous
   Relay and Headless instances using their existing procedures.
2. In the Headless checkout run `python3 -B build_sdk.py`. This produces
   `qso-headless-0.9.0.zip`. The filename is historical. Use the build from
   this branch containing `serve_network` and `next_route`.
3. Enable the multi-network API in the station environment. Keep the clean
   Android image, token, APK and other settings used by the existing station.
   Rebuild the fast reader when upgrading the Headless checkout.

```bash
export HEADLESS_NETWORKS=1 HEADLESS_DMR=1 HEADLESS_PTT=1
export HEADLESS_PREWARM=1 HEADLESS_FAST_READER=1 HEADLESS_SETUP=1
export HEADLESS_MICROPHONE=1 HEADLESS_NOTIFICATIONS=1
```

For a WSL station already using the clean Cuttlefish image and a saved
token, an example launch from the Headless checkout is

```bash
sudo bash build-reader.sh
export HEADLESS_APK="$HOME/hamnet-station/qsoone.apk"
export ANDROID_IMAGE=hamnet-relay-clean:wsl
export HEADLESS_TOKEN="$(cat "$HOME/.config/qso-one-headless/token")"
sudo --preserve-env=HEADLESS_NETWORKS,HEADLESS_DMR,HEADLESS_PTT,HEADLESS_PREWARM,HEADLESS_FAST_READER,HEADLESS_SETUP,HEADLESS_MICROPHONE,HEADLESS_NOTIFICATIONS,HEADLESS_APK,ANDROID_IMAGE,HEADLESS_TOKEN bash start.sh
```

The manager stays in the foreground. Leave it open. Use a second terminal
for Relay. Keep Headless private. Each answered call requires ready standby,
a linked enrollment, a fresh code and the caller's licence confirmation.

## Set up the dedicated SIP extension

In Relay's `station.toml`, keep `remember_browser = true` under
`[authorization]`. Replace the existing `[voip]` section with your settings.
Keep the contact extension for manual approvals separate from this account.

```toml
[voip]
enabled = true
number = "12345678"
username = "12345678"
registrar = "sip.example.org"
port = 5060
bind = "192.0.2.10"
local_port = 5062
rtp_port = 40000
language = "en"
trust_caller_id = true
password_file = "/etc/hamnet-relay/voip/password"

[voip.destinations.m17]
"42" = "M17-TEST A"

[voip.destinations."iax direct"]
"10" = "Home"
```

Replace the example addresses, extension and shortcuts. Use an IPv4
interface **on the Linux Docker host** reachable from the PBX. Choose
`en` or `pt`. Use the station's exact saved profile or visible destination
labels. Leave out unused shortcut tables. No operator credentials belong
in these tables.

- **Direct access** requires UDP SIP and two-way RTP. The gateway expects
  INVITEs from the configured registrar IPv4 and port. Allow only the
  intended PBX and its media peers. Use G.711 PCMU or PCMA and RFC 4733
  telephone events. Set the PBX to send continuous audio without silence
  suppression. The gateway stops forwarding stale microphone frames and
  ends calls after 12 seconds without RTP.
- **WireProxy access** can use a dedicated instance of the
  [HAMNET-HOIP gateway](https://github.com/lgpintomkt/hamnet-hoip-bridge)
  running on the same Linux host. Run its `gateway` command with the
  correct PBX, media network and WireProxy configuration. Keep the real
  HAMNET PBX in `registrar` and `port`. Set `bind = "127.0.0.1"`,
  `local_port = 15062` and `proxy_port = 15061` under `[voip]` to match
  its client and SIP ports. Allocate separate client, gateway, tunnel
  and SOCKS ports if another bridge already uses them. Do not start a
  second WireGuard peer with the same keys. An HTTP tunnel to the Relay
  page alone does not provide SIP or RTP connectivity.
- Enable `trust_caller_id` only where the PBX enforces HAMNET caller IDs.
  Unrecognized numbers are prompted for a HAMNET ID. On mixed trunks
  where external identities can resemble a HAMNET ID, set it to false
  to prompt everyone. All callers must supply TOTP.
- One active call is supported. There is no outbound dialer. SIP and RTP
  here use plain UDP. Keep them on the designated private network or tunnel.

## Launch Relay

Save the dedicated account secret once using the hidden prompt. The command
writes the default password file as root with group 10001 and mode 0640.
Only the SIP service mounts this file. Keep the Headless SDK in the default
location below or supply your own absolute path.

```bash
sudo bash wsl.sh voip-password
sudo env HEADLESS_SDK="$HOME/hamnet-station/qso-headless-0.9.0.zip" \
  bash wsl.sh hamnet 44.148.209.191 cr7cke-2.wg.hamnet.cloud
sudo bash wsl.sh voip-logs
curl -fsS http://localhost:9443/health
```

Replace the example HAMNET address and hostname for another station.
Preserve existing station environment options such as `RELAY_REQUIRE_OTP=1`
if used. The VoIP overlay enables automatic login enrollment. It leaves
the browser's OTP requirement under the station owner's control.
The SIP health check requires registration. Relay health reports standby
separately. A successful registration alone does not verify two-way audio.

## Caller experience

1. On the HAMNET web page, complete approval and authenticator enrollment.
   Under **Telephone access**, select **Enable telephone access**. Note
   the displayed gateway number and your personal HAMNET ID.
2. Dial the gateway. If prompted, enter your ID and #. Enter a fresh six-digit
   authenticator code. The web and telephone share replay protection.
3. Confirm licensed operation and select the diagnostics preference.
   Dial the [network key](voip-gateway.md#network-keys) during the announcement.
   Enter a destination followed by #. DMR goes straight to the BrandMeister
   group. A soft click every second indicates setup is in progress.
4. Wait for listening. Dial *9 and wait for the readiness prompt, then
   press 9 to start PTT. Wait for the short tone to speak. Press # to
   release. The gateway caps a transmission at about 29 seconds.
5. Dial *3 to leave the room and switch networks on the same lease.
   Hang up to end the session. The station prepares a clean guest.

## Acceptance and rollback

Before routing public calls, verify the approved phone and external-ID
paths, rejection of a reused code, web/phone contention, a known receive
destination on each intended network, switching, enrollment revocation,
and recovery after SIP loss. Check the first transmit and release only on
an authorized test destination. Verify the actual radio returns to receive.
Run Headless's [network tests](https://github.com/lgpintomkt/qso-one-headless/blob/feat/voip-gateway/NETWORKS.md)
during a separate maintenance window.

**Rollback** after the caller disconnects, run `sudo bash wsl.sh stop`
from this checkout. Set `enabled = false` under `[voip]` and restart
the previous web deployment with its original settings. Stop or roll back
Headless separately if required. The stop command preserves volumes.

**Verification boundary**. Local tests cover synthetic calls and all network
key mappings. End-to-end operation through a real PBX, WireProxy and Android
on each network still requires station acceptance. This candidate uses
PJSUA2 and Piper with pre-rendered prompts. Review the dependency and voice
model licenses before redistributing images.
