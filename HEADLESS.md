# QSO One Headless deployment

Relay needs Headless 0.9.3 with streamed standby. The station owns boot, guest disposal, input, setup automation and media conversion. Start it independently. Set HEADLESS_PREWARM=1 in its manager and API environments. Its API waits for the manager socket and prepares the guest without a browser request.

## Local WSL

1. Stop the old deployment before changing branches. Do not share a Cuttlefish instance or ports with another station.
2. Run the station launcher with qsoone.apk and leave it open. It writes the token to ~/.config/qso-one-headless/token in the WSL account.
3. In the Relay checkout run `sudo bash wsl.sh start`. This uses Linux host networking for the backend to reach 127.0.0.1:8787. The backend serves only a Unix socket to nginx. The station must run on the same Docker host.
4. Open http://localhost:9443 and wait for readiness. The local listener is trusted. Keep it on loopback. Confirm your licence and diagnostics choice, then connect. Log in using QSO One. Select any network that your account supports.
5. Disconnect in Relay. Headless discards that guest and prepares another. Stop Relay with `sudo bash wsl.sh stop`. Stop Headless separately.

## HAMNET deployment

Keep the existing station.toml and authorization and login key volumes. Use
`sudo bash wsl.sh hamnet IP [hostname]` with the assigned HAMNET address.
The HAMNET listener is published on loopback port 18080. Route only this
listener through the operator tunnel. Preserve the Host and Origin checks.
Use the normal approval and enrollment process. With RELAY_AUTO_LOGIN=1
and an approved browser with a saved enrollment, Relay checks the one-time
code and passes the login to Headless for that session. Protect operator
traffic with a trusted encrypted tunnel. Microphone capture needs a secure
browser context such as localhost. Never publish the local administration
listener, API, ADB, station token or session URLs to operators.

## Separate station

Set HEADLESS_URL to the trusted HTTPS station base without /v1. Set
HEADLESS_TOKEN_FILE to a private file containing the shared bearer token
or supply HEADLESS_TOKEN through the backend environment. Preserve
WebSocket upgrades, Authorization and long connections at the private
station proxy. Run `bash start.sh` and `bash start.sh down` with the same
configuration. RELAY_DISPLAY accepts balanced (default), fast, economy,
turbo or png.

## Checks

GET /health on Relay reports standby, ready and busy. The gateway polls
GET /v1/station and requires v1, streamed_standby, manager_socket,
bridge_online and a ready guest. An unavailable or incompatible station
never triggers a cold session. Check the station launcher if the page
stays on preparing. An HTTP 409 during handoff requires a fresh operator
request. There is no automatic login, talkgroup or PTT replay.

The screen and sound use /control and /audio. Relay requests no DMR-specific
automation or PTT socket. Hold the on-screen QSO One PTT to talk. The
session ends on disconnect, including loss of the control connection.
