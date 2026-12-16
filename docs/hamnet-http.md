# Test Relay over a dedicated HAMNET WireProxy tunnel

This optional WSL profile serves the Relay page, health check and WebSocket signaling over HTTP port 80. The station owner approves each remote session locally. Keep the telephone bridge separate. Localhost and existing HTTPS deployments retain their behavior.

**Use a controlled test station.** HTTP exposes the page and signaling to observation or modification. A local approval limits who can start a guest but cannot authenticate the connection against interception. Do not enter credentials or use personal accounts. Approval gives control of the entire disposable Android guest if a media route is available. The port 80 tunnel alone cannot carry Cuttlefish's direct WebRTC connection. WebRTC uses encrypted media and the microphone is unavailable on remote HTTP. If encrypted media is prohibited on your path, limit testing to the page, health check and approval prompt. Cancel without approving.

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

5. From a different HAMNET client, open http://44.148.209.191/health and then http://44.148.209.191/ over HTTP. The health endpoint reports the backend, busy flag and presence of the guest socket. Socket presence alone cannot prove the manager or media path is working. Opening the page does not boot a guest. Select **Request session**. A ten-digit number confirms the WebSocket round trip. Cancel to finish a signaling-only test.
6. Only for a trusted test where WebRTC is permitted, verify the number independently with the operator and run the following in a third WSL terminal in the new checkout within two minutes. Replace 0123456789 with the actual code, keeping leading zeros.

```bash
sudo bash wsl.sh approve 0123456789
```

A new Android guest should start. If video cannot connect, cancel the request. The browser needs a route to the guest's WebRTC candidates. Do not open ADB, Cuttlefish management ports or the regular localhost port 9443 to HAMNET. Do not change the Internet connection used by QSO One.

## Stop or roll back

Stop WebDV WireProxy first, then press Ctrl+C in the manager terminal. Run `sudo bash wsl.sh stop` in the checkout. To return to local operation run `sudo bash wsl.sh start`. To restore the test page, start the original Python probe before restarting the dedicated WireProxy. Never forward port 80 directly to 9443.

## Tests

Run `python3 -m unittest -v` and `node --test test_client.cjs`. These tests simulate the tunnel and browser controls. Verify the actual nginx listener, WireProxy and remote browser on the station.
