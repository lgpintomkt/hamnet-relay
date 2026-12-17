# Test Relay over a dedicated HAMNET WireProxy tunnel

This optional WSL profile serves the Relay page, health check and WebSocket signaling over HTTP port 80. The station owner approves remote browsers locally. Keep the telephone bridge separate. Localhost and existing HTTPS deployments retain their behavior.

**Owner security notice.** HTTP exposes the page, screen contents, taps and signaling to observation or modification. Approval cannot protect the connection from interception. Explain this to operators before authorizing a test. Use a disposable guest with no credentials or personal data. Do not sign in with a real account or leave the station open unattended.

## Configure the operator

From the checkout in WSL, copy the template once with `cp -n station.toml.example station.toml` and edit `station.toml`. Verify the station identity, phone, Winlink address, gateways and repeater before starting. The station and contact sections are public. Keep credentials and WireGuard keys out of this file. Remove unused contact tables, including any associated gateway entries. Restart after edits. The hostname in the profile describes the station. The command line still controls the exact allowed hostname.

## Using an assigned address

In Ubuntu WSL stop the previous WebDV WireProxy and guest manager with Ctrl+C in their respective terminals. Run `sudo bash wsl.sh stop` in the old checkout. Leave the HOIP bridge running. In the new checkout, start the station with the address and exact assigned hostname. Omit the hostname for IP-only operation.

```bash
sudo bash wsl.sh hamnet 44.148.209.191 cr7cke-2.wg.hamnet.cloud
```

In a second terminal test the listener directly, bypassing DNS. Then restart the dedicated WireProxy with the existing configuration.

```bash
curl --noproxy '*' -fsS -H 'Host: cr7cke-2.wg.hamnet.cloud' http://127.0.0.1:18080/health
wireproxy -n -c ~/webdv.conf && wireproxy -c ~/webdv.conf -i 127.0.0.1:9080
```

In Firefox on another HAMNET connection, compare [hostname health](http://cr7cke-2.wg.hamnet.cloud/health) with [IP health](http://44.148.209.191/health). Both should return JSON with approval_required true. If just the name fails to resolve, check that the client or its proxy uses a resolver that knows this HAMNET name and that the browser proxy rules include both destinations. If you see 403, verify the Host and the exact hostname passed at startup. The launcher does not register DNS or modify WireGuard.

## Display and controls

After approval, the HAMNET profile sends an Android screen image over the existing WebSocket, then updates at most once per second. It skips unchanged images, keeps only a digest for comparison, and writes no screenshots to disk. RF bandwidth depends on display size and activity. Test with taps, the Android on-screen keyboard and Back. Disconnect to release the guest. For optional two-way audio and press-and-hold controls see [WebDV voice](voice.md). Direct HTTP pages cannot capture microphone input. Swipe gestures and full-motion video remain unavailable in this profile. Localhost and HTTPS retain WebRTC. If a browser blocks local playback, choose **Start video**.

## Browser access

Enter your callsign and choose **Request access**. If automatic alerts are enabled the station queues a Winlink notification. Contact the operator with the eight-digit code for faster review. Callsigns are self-reported. Verify the operator independently before approving the matching code. Anyone who can reach the site can submit a request. The queue holds up to 256 pending requests.

The Winlink address opens a draft in the default mail handler. To stay on HAMNET, use **Copy request message** and paste into a Winlink client configured for a reachable Telnet Post Office. The operator can also receive the code by VoIP or radio. See [automatic Winlink alerts](winlink.md) to enable the optional outbound mail server. The gateway list is configurable and availability can vary.

Requests last 24 hours by default. You may close the page and return in the same browser profile at the same hostname. The IP address and DNS name have separate cookies. Once approved, choose **Connect** for each new disposable Android session. An idle request or approval never reserves Android. **Forget this browser** removes the grant. Clearing cookies locally loses access and can leave an unused grant on the station.

Manage grants from another WSL terminal. Use the actual code including leading zeros. Each approval command below is an alternative.

```bash
sudo bash wsl.sh pending
sudo bash wsl.sh approve 01234567
sudo bash wsl.sh approve 01234567 7d
sudo bash wsl.sh approve 01234567 permanent
sudo bash wsl.sh reject 01234567
sudo bash wsl.sh users
sudo bash wsl.sh extend CT1ABC 7d
sudo bash wsl.sh revoke CT1ABC
```

The example permits three approved browsers per callsign and grants 30 days by default. Durations use positive integer minutes, hours or days (m, h, d). Extend adds time to every unexpired finite grant for a callsign. Revoke deletes approvals and pending requests for that callsign. Expiry and revocation block future connections. To end an active session immediately, stop the station. Set `remember_browser = false` for one connection per approval. Only manual approvals with a required callsign are supported.

The backend stores callsigns, pending codes, times and token digests in the Docker volume `relay-pwa_authorizations`. Normal stops preserve it. Protect the volume and avoid removing volumes during upgrades. The host-only HttpOnly cookie has a 400-day lifetime subject to browser policy, even for a permanent server grant. Plain HTTP can expose this cookie to replay. Prefer short durations and supervise access.

## Switch from the probe

1. Close Relay tabs. Stop the dedicated WebDV WireProxy process with Ctrl+C, then stop the Python probe. Leave the HOIP bridge running. If the previous WSL manager is running, stop it with Ctrl+C and run `sudo bash wsl.sh stop` in the previous checkout. This takes the old Relay frontend offline.
2. Use a separate directory for the new version. Run the following in Ubuntu WSL with the same Docker engine, previously built hamnet-relay-clean:wsl image and QSO One APK as in the [WSL guide](wsl.md). Replace the example address with the new peer's IPv4 address without the prefix length. The profile accepts 44.128.0.0/10 addresses only.

```bash
sudo bash wsl.sh hamnet 44.148.209.191
```

3. Keep the manager running. From a second WSL terminal verify that the dedicated listener returns JSON with approval_required true. A client claiming localhost on this listener must receive 403.

```bash
curl --noproxy '*' -fsS -H 'Host: 44.148.209.191' http://127.0.0.1:18080/health
curl --noproxy '*' -i -H 'Host: localhost:9443' http://127.0.0.1:18080/health
```

4. Keep the private WebDV configuration outside the repository. Its existing server tunnel should be the only forwarding rule needed for this test.

```ini
[TCPServerTunnel]
ListenPort = 80
Target = 127.0.0.1:18080
```

Start the dedicated process in the same WSL distribution. Keep it running.

```bash
wireproxy -n -c ~/webdv.conf && wireproxy -c ~/webdv.conf -i 127.0.0.1:9080
```

5. From a different HAMNET client, open http://44.148.209.191/health and then http://44.148.209.191/ over HTTP. The health endpoint reports the backend, busy flag and presence of the guest socket. Socket presence alone cannot prove the manager or media path is working. Opening the page does not boot a guest. Enter your callsign and select **Request access**. Cancel to test without starting a guest.
6. Verify the request independently, approve it as described above, then select **Connect** in the browser.

A new Android guest should start. The screen should appear after QSO One starts. If capture fails, check the guest manager terminal and ADB. Do not open ADB, Cuttlefish management ports or the regular localhost port 9443 to HAMNET. Do not change the Internet connection used by QSO One.

## Stop or roll back

Stop WebDV WireProxy first, then press Ctrl+C in the manager terminal. Run `sudo bash wsl.sh stop` in the checkout. To return to local operation run `sudo bash wsl.sh start`. To restore the test page, start the original Python probe before restarting the dedicated WireProxy. Never forward port 80 directly to 9443.

## Tests

Run `python3 -m unittest -v` and `node --test test*.cjs`. These tests simulate the tunnel and browser controls. Verify the actual nginx listener, WireProxy and remote browser on the station.
