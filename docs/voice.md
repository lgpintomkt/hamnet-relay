# Experimental WebDV voice over HAMNET

Relay still uses HTTP port 80 on HAMNET. Audio travels on a second plain WebSocket through the same WireProxy rule. No TURN, external service or additional exposed port is required. The station tab uses WebRTC locally with Cuttlefish. This does not change QSO One's Internet connection.

**Privacy:** HAMNET traffic can be read, altered or replayed, including voice, screen, taps, session keys and approval cookies. Test under supervision without sensitive data. Use a trusted copy of the operator files. Never execute a helper downloaded from an unverified HTTP server.

## Station owner

1. Stop the previous manager with Ctrl+C and run the following in WSL from the updated checkout. Keep your existing station.toml and approval volume.

   ```bash
   sudo bash wsl.sh stop
   sudo bash wsl.sh hamnet 44.148.209.191 cr7cke-2.wg.hamnet.cloud
   ```
2. Keep the dedicated WireProxy running as usual. On the station PC open [Station audio](http://localhost:9443/bridge.html) in a browser with working local Cuttlefish WebRTC. Select **Start audio bridge** before the remote operator connects. Leave this tab running and exempt it from sleep. No local microphone permission is needed. Opening the normal localhost homepage would start a separate guest.
3. Verify the requesting operator independently and approve the helper's new browser code in another WSL terminal with `sudo bash wsl.sh pending` and `sudo bash wsl.sh approve 01234567` using the actual code. The bridge should show **Connected to Android**. It returns to waiting on disconnect. Restart it after restarting the backend.
4. Operators who connect directly over HAMNET HTTP can listen when the bridge is active. Use the browser check below to determine whether the optional helper is needed. Without the bridge, the screen and tap controls remain available.

## Remote operator

### Browser-only access

Start the station bridge as above. Open the HAMNET station directly and choose **Set up microphone** or **Test microphone** before connecting. The check runs locally for five seconds and does not start Android. Desktop Firefox with a hostname exception has been confirmed by the operator on CR7CKE-2. The browser still needs permission. Exceptions do not encrypt HTTP or authenticate the station. Use an isolated test profile and remove the exception after testing. No helper is needed if the check works. Connect, enable audio and select **Mic off** to start sharing. Use QSO One's PTT.

### Optional helper

The helper runs on the same device as the microphone. Extract the operator ZIP or use the repository root. It needs Python 3.9 or later and no additional packages. This build targets CR7CKE-2 and its dedicated IPv4 address. For another deployment edit HOST and ADDRESS in operator_voice.py before distributing the helper.

- Windows with a HAMNET route: run `py -3 operator_voice.py` from the extracted directory.
- Linux, macOS or Android with a Python terminal such as Termux: run `python3 operator_voice.py` there and keep it running. On Android keep the terminal process awake. The VPN needs to route the terminal app too.
- If only your browser has HAMNET through a local SOCKS5 proxy, pass its actual port, for example `py -3 operator_voice.py --socks 1080`. Use a reachable operator-side SOCKS5 listener with no authentication. Do not copy station keys. The helper does not inherit browser proxy settings.
- iPhone/iPad support is unverified. A Python runtime that suspends when you switch to Safari will interrupt the connection. A Home Screen shortcut alone cannot provide this service.

Open [Relay voice](http://127.0.0.1:18765/) in the same device's browser. Keep loopback outside any browser proxy. Use **Test microphone** first to verify input locally without contacting the station. The five-second test uses the same audio encoder and sends nothing. Return to Relay, request approval and choose **Connect**. The helper's address has a separate cookie, so the first connection needs its own approval. Future connections still start a fresh Android guest.

Use headphones. Select **Enable audio** to listen. When ready, choose **Mic off** to turn sharing on and grant browser permission. **Mic on** means the station receives your microphone continuously. Grant QSO One microphone access inside Android when prompted. Hold the on-screen QSO One PTT to talk and release to finish. Confirm it releases on Android before relying on this setup. Turn sharing off or disconnect when done. Hiding the operator tab stops capture. Ctrl+C stops the helper.

## Checks and limitations

- If the local mic test fails, check OS and browser microphone permissions and confirm the exact loopback URL. The client needs AudioWorklet. No browser security settings need to be disabled.
- If the bridge stays offline, check the station's localhost WebRTC setup, start the bridge and reconnect. If the bridge reports WebRTC failure, troubleshoot local Cuttlefish media and WSL port forwarding. A working PNG display does not prove that the local media path works.
- If the local test and bridge work but the other end hears silence, check Android's QSO One permission and input selection. Verify both directions with another operator before normal use.
- Voice uses 8 kHz mono logarithmic PCM in 40 ms packets, about 64 kbit/s per direction before overhead. The display is still slow. Congestion and packet loss can delay audio and PTT release. A held press requires periodic refresh and cancels after about four seconds without refresh. Disconnect or stop the station if PTT sticks.
- The helper binds IPv4 loopback only. Its HTTP and WebSocket routes are restricted to the configured station and local assets. Never expose it or the station bridge to the network. The helper serves local code, and does not fetch scripts from the station.
- For screen-only operation stop the bridge and reconnect from the normal station URL. No approval database migration is needed.
