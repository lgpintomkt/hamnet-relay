# HAMNET Relay

![HAMNET-HOIP Bridge banner](docs/hamnet-relay-banner.png)

**An installable web client for a remote QSO One station.** Open Relay in a browser to see the Android display, operate QSO One with touch or a keyboard, and send microphone audio to the station.

[Deploy the QSO One Headless backend](HEADLESS.md). This branch requires a separate Headless station running version 0.9.3 or later.

The goal is to let an operator reach the station over HAMNET RF while the server provides QSO One's Internet connection. The operator manages WireGuard and routing outside Relay. This is the first ever **WebDV** system. It was built around **QSO One** today with the architecture to support additional platforms in the future.

## What is WebDV?

We use the term **WebDV** (Web-based Digital Voice) to describe a way of operating an amateur radio digital voice station remotely. The station runs the digital voice software. The operator uses a browser to listen, speak and control it. This functions as the digital counterpart to WebSDR, differing in that it enables remote control of a digital station rather than an analog station managed via digital software.

For example, a radio club can host a QSO One WebDV station on HAMNET, accessible over the RF backbone or a VPN tunnel. Using a 2.4 GHz, 5 GHz, or 6 GHz link, any ham operator can log in and connect to almost any major digital voice mode—AllStarLink, EchoLink, IAX Direct, DMR, System Fusion (YSF/FCS), D-STAR, P25, M17, and NXDN—plus QSO One’s Beacon rooms and remote HF SDR receivers.

## How HAMNET Relay implements WebDV

HAMNET Relay is a self-hosted implementation of WebDV. **QSO One is the first supported digital voice system.** We plan to support other systems in the future.

- **Station owners** run Relay and QSO One on their own server. They manage user access, authentication, network routing, and Internet connectivity for QSO One.
- **Operators** connect to the station over HAMNET using a desktop browser or the **installable Progressive Web App (PWA)**, which can be added installed on any Android or iOS smartphone for a native-like experience. Relay streams the station's display and audio to the client while sending microphone audio and controls back to the station.
- **Dedicated single-operator sessions.** Each station serves one operator at a time—Headless prepares a fresh guest before each session and removes it when the session ends.

### Roadmap: Relay Lite

Future releases will introduce **Relay Lite**, a dedicated native Android application designed to simplify operation on PoC radios and other streamlined PTT devices without needing a full remote screen interface.

#### Operational Status

This service is currently operational and running on HAMNET at:

**http://cr7cke-2.wg.hamnet.cloud/**

> **Note:** This host is only accessible from within the **HAMNET** network. You must be connected either via a local **RF access point** or an active **HAMNET VPN tunnel** to reach it.

This WebDV system is hosted at a site designed for communications resilience, with:

- **Primary Internet:** Starlink low Earth orbit (LEO) satellite connectivity.
- **Backup Internet:** LTE cellular connectivity.
- **Uninterruptible power supply (UPS):** short-term power continuity during outages and generator startup.
- **Power generator:** backup electricity for extended grid failures.

The combination of independent Internet access technologies and layered backup power provides a high degree of resilience, including during major infrastructure disruptions and catastrophic events. Continued operation still depends on equipment, fuel, and the availability of the operationals during a crisis. Hence why multiple relay sites on HAMNET could greatly improve the resilience of this service.

> [!IMPORTANT]
> Each accepted PWA connection starts a disposable Android guest. The station requires a trusted clean image and a host guest manager. Use the [deployment guide](docs/station.md) to configure authenticated HTTPS and test isolation before granting access.

<p align="center">
  <img src="docs/loading.png" width="640" alt="Relay preparing the QSO One screen">
</p>

## 🚀 Deploy your own WebDV station on HAMNET

HAMNET Relay is designed to operate as a remotely accessible digital voice station over HAMNET.

Station owners can deploy their own WebDV infrastructure, allowing authorized amateur radio operators to access QSO One through a standard web browser or an installable Progressive Web App (PWA).

The station provides the Internet connectivity required by QSO One, while operators can access the station through the HAMNET RF backbone or a HAMNET VPN connection.

### Architecture

HAMNET Relay uses two independently deployed components.

| Component | Responsibility |
| --- | --- |
| [HAMNET Relay](https://github.com/lgpintomkt/hamnet-relay) | Web interface, PWA, operator authentication, OTP, access control and administration |
| [QSO One Headless](https://github.com/lgpintomkt/qso-one-headless) | Android virtualization, station prewarming, QSO One automation, audio and remote display |

```mermaid
flowchart TD
    A[Amateur Radio Operator] --> B[HAMNET RF or VPN]
    B --> C[WebDV Station]
    C --> D[HAMNET Relay]
    D --> E[Authentication and OTP]
    D --> F[QSO One Headless API]
    F --> G[Disposable Android Guest]
    G --> H[QSO One]
    H --> I[Digital Voice Networks]
```

Each station serves one operator at a time. QSO One Headless prepares a clean Android guest in advance, allowing the next operator to connect without waiting for a complete Android boot.

## 📋 Prerequisites

Before deploying a station, ensure you have the following.

### Station infrastructure

- A dedicated Linux host or compatible WSL2 environment.
- Hardware virtualization with KVM support.
- TUN networking support.
- Docker Engine and Docker Compose v2.
- Python 3.11 or later.
- A compatible Android Cuttlefish image.
- A separately obtained QSO One APK.
- Reliable Internet connectivity for QSO One.

### HAMNET connectivity

- An assigned HAMNET IPv4 address within `44.128.0.0/10`.
- A working HAMNET connection through RF or VPN.
- An optional assigned hostname under `wg.hamnet.cloud`.
- A configured tunnel or forwarding service capable of reaching the Relay operator listener.

> [!IMPORTANT]
> HAMNET Relay does not establish or manage your HAMNET connection. WireGuard, WireProxy, RF connectivity, routing and firewall configuration are managed independently by the station owner.

## 1. Deploy QSO One Headless

Start by installing the station backend.

```bash
git clone https://github.com/lgpintomkt/qso-one-headless.git
cd qso-one-headless
```

Follow the [QSO One Headless installation instructions](https://github.com/lgpintomkt/qso-one-headless#readme) to prepare the Android environment.

HAMNET Relay requires **QSO One Headless v0.9.3 or later** with streamed standby support.

Enable automatic station prewarming in the Headless manager and API environments.

```bash
export HEADLESS_PREWARM=1
```

The Headless service should remain running independently of HAMNET Relay.

With prewarming enabled, the station will automatically:

- Start a clean Android guest.
- Launch QSO One.
- Prepare the application up to the amateur radio licence prompt.
- Wait for an authorized operator.
- Hand the prepared guest to HAMNET Relay.
- Dispose of the guest when the session ends.
- Prepare a fresh guest for the next operator.

The licence confirmation and diagnostic preferences remain individual operator decisions.

### Connecting Relay to Headless

For a deployment running on the same host, Relay uses the following defaults.

| Setting | Default |
| --- | --- |
| Headless API | `http://127.0.0.1:8787` |
| Authentication token file | `~/.config/qso-one-headless/token` |
| Display profile | `balanced` |

Ensure the token file contains the same bearer token configured in QSO One Headless and is readable only by the intended station account.

If the station launcher has already created this file, retain it.

For deployments using a separate Headless server, see the [Headless deployment guide](HEADLESS.md).

## 2. Install HAMNET Relay

Open a second terminal and clone the repository.

```bash
git clone https://github.com/lgpintomkt/hamnet-relay.git
cd hamnet-relay
```

Create the station configuration file.

```bash
cp station.toml.example station.toml
nano station.toml
```

Existing installations should retain their current `station.toml` file.

## 3. Configure your station

Edit `station.toml` with your station's public information, contact details and authorization policy.

Example configuration for the CR7CKE-2 station:

```toml
[station]
name = "CR7CKE-2"
operator = "CR7CKE"
hostname = "cr7cke-2.wg.hamnet.cloud"
location = "Fátima"
municipality = "Ourém"
country = "Portugal"

[contact.hamnet_voip]
extension = "237370235232"
voice = true
text = true

[contact.winlink]
address = "CR7CKE@winlink.org"
hf = true
hamnet = true
show_instructions = true

[authorization]
mode = "manual"
require_callsign = true
remember_browser = true
default_duration = "30d"
request_expiry = "24h"
max_devices = 3

[notifications]
enabled = false
mycall = ""
route = "cms"
```

Replace the example values with your own station information.

### Authorization settings

| Setting | Description |
| --- | --- |
| `mode` | Defines how operator access is authorized. |
| `require_callsign` | Requires operators to identify themselves with a callsign. |
| `remember_browser` | Allows approved browsers to retain authorization. |
| `default_duration` | Default validity period of an approved browser. |
| `request_expiry` | Maximum lifetime of a pending access request. |
| `max_devices` | Maximum number of approved devices per operator. |

Optional contact information and Winlink notifications can also be configured.

See the [Winlink configuration guide](docs/winlink.md) for additional information.

## 4. Configure operator authentication

HAMNET Relay supports browser approval, encrypted credential enrollment and time-based one-time passwords (TOTP).

For a production station requiring OTP authentication, create or edit the Compose environment file.

```bash
nano .env
```

Add the following settings.

```dotenv
RELAY_AUTO_LOGIN=1
RELAY_REQUIRE_OTP=1
RELAY_DISPLAY=balanced
```

### Available authentication options

| Setting | Description |
| --- | --- |
| `RELAY_AUTO_LOGIN=1` | Enables automatic QSO One login for enrolled operators. |
| `RELAY_REQUIRE_OTP=1` | Requires OTP authentication for remote operator sessions. |
| `RELAY_REQUIRE_OTP=0` | Allows approved operators to use the manual login flow. |

Keep automatic login enabled when requiring OTP.

Operators must complete the enrollment process before they can use an OTP-only station.

> [!NOTE]
> Browser approval and OTP enrollment are separate processes. Approving a browser does not automatically enroll the operator's QSO One credentials.

## 5. Start the production station

Start HAMNET Relay using your assigned HAMNET IPv4 address and hostname.

```bash
sudo bash wsl.sh hamnet YOUR_HAMNET_IP YOUR_HOSTNAME
```

For example, replace the example IP below with the address assigned to your station.

```bash
sudo bash wsl.sh hamnet 44.128.0.10 cr7cke-2.wg.hamnet.cloud
```

If your station does not have a hostname, you can use the assigned IP address alone.

```bash
sudo bash wsl.sh hamnet 44.128.0.10
```

The launcher builds and starts the Relay containers, loads the station configuration and connects to the private QSO One Headless API.

## 6. Publish the station on HAMNET

The HAMNET deployment exposes a dedicated operator listener on the station host.

| Service | Local endpoint | Exposure |
| --- | --- | --- |
| HAMNET operator interface | `127.0.0.1:18080` | Forward through HAMNET |
| Local trusted interface | `127.0.0.1:9443` | Local only |
| Local backoffice | `127.0.0.1:9460` | Local only |
| QSO One Headless API | `127.0.0.1:8787` | Private only |

Configure your existing HAMNET tunnel or forwarding service to route incoming HTTP traffic on the station's assigned HAMNET address to the operator listener.

| Source | Destination |
| --- | --- |
| `YOUR_HAMNET_IP:80` | `127.0.0.1:18080` |

### WireProxy example

If you use WireProxy, the following TCP server tunnel can be added to your existing configuration.

```ini
[TCPServerTunnel]
ListenPort = 80
Target = 127.0.0.1:18080
```

Restart WireProxy using your existing service management procedure.

The station should then be reachable through the assigned HAMNET address or hostname.

```text
http://YOUR_HOSTNAME/
```

For example, the original WebDV station is available at:

**http://cr7cke-2.wg.hamnet.cloud/**

> [!WARNING]
> Only forward the dedicated HAMNET operator listener on port `18080`.
>
> Never expose the trusted localhost interface, administration dashboard, Headless API, Android debugging ports, Docker socket or authentication tokens to remote operators.
>
> Preserve HTTP Host and Origin headers and WebSocket connections. Protect operator traffic with a trusted encrypted tunnel and comply with the applicable amateur radio regulations.

## 7. Verify station readiness

From the station host, check the Relay health endpoint.

```bash
curl -s http://localhost:9443/health | python3 -m json.tool
```

A ready and unoccupied station should report the following state.

```json
{
    "http": "ok",
    "busy": false,
    "standby": "ready",
    "ready": true,
    "approval_required": false
}
```

The local trusted interface reports `approval_required` as `false`.

Verify the HAMNET operator listener separately using your configured hostname.

```bash
curl -s \
  -H "Host: cr7cke-2.wg.hamnet.cloud" \
  http://127.0.0.1:18080/health \
  | python3 -m json.tool
```

The HAMNET listener should report `approval_required` as `true`.

### Station states

| State | Meaning |
| --- | --- |
| Preparing | Headless is preparing a clean Android guest. |
| Ready | A verified guest is available for an operator. |
| Occupied | Another operator is using the station. |
| Offline | Relay cannot establish availability through the Headless API. |

The initial Android preparation may take several minutes, depending on the host hardware.

Once the station is ready, operators can connect using the prewarmed guest.

## 8. Manage operator access

HAMNET Relay includes a local administration dashboard for managing browser approvals and automatic login enrollment.

Start the dashboard from the Relay repository.

```bash
sudo python3 -I tools/backoffice.py
```

Open the complete private URL printed in the terminal on the station computer.

The dashboard allows station administrators to:

- Review pending access requests.
- Approve or reject operator browsers.
- Review existing authorizations.
- Generate offline enrollment files.
- Import encrypted enrollment replies.
- Manage automatic login enrollment.

The dashboard generates a new private access key each time it starts.

Keep this URL confidential and stop the dashboard with `Ctrl+C` when finished.

### Command-line administration

Station owners can also manage operator access from the terminal.

| Action | Command |
| --- | --- |
| List pending requests | `sudo bash wsl.sh pending` |
| List authorized users | `sudo bash wsl.sh users` |
| Approve a request | `sudo bash wsl.sh approve CODE` |
| Approve for 30 days | `sudo bash wsl.sh approve CODE 30d` |
| Reject a request | `sudo bash wsl.sh reject CODE` |
| Extend authorization | `sudo bash wsl.sh extend CALLSIGN 30d` |
| Revoke authorization | `sudo bash wsl.sh revoke CALLSIGN` |

Always verify the operator's identity and request code through an independent trusted communication channel before granting access.

For automatic login and OTP provisioning, follow the [operator enrollment instructions](enrollment/README.md).

## 9. Test the live station

Before opening the station to other operators, perform an end-to-end acceptance test from a separate HAMNET-connected device.

- [ ] The assigned HAMNET hostname resolves correctly.
- [ ] The WebDV interface is reachable through HAMNET.
- [ ] An unauthorized browser cannot start a session.
- [ ] Browser approval works correctly.
- [ ] OTP enrollment and authentication work correctly.
- [ ] The station reports readiness before accepting a connection.
- [ ] QSO One opens successfully using the prepared guest.
- [ ] Remote display, touch and keyboard input work.
- [ ] Receive audio is available.
- [ ] The browser can obtain microphone permission.
- [ ] Authorized PTT operation works.
- [ ] A second operator cannot interrupt an active session.
- [ ] Disconnecting removes the disposable Android guest.
- [ ] A fresh guest is prepared automatically.
- [ ] No previous operator credentials or session data are visible.

> [!IMPORTANT]
> Browser microphone capture requires a secure browser context. Verify microphone availability on the actual operator devices and deployment before advertising transmit capability. A remote HTTP address may allow viewing and listening while preventing microphone access.

## 10. Stop or restart the station

To stop HAMNET Relay, run:

```bash
sudo bash wsl.sh stop
```

To start it again in production mode, use the same HAMNET address and hostname.

```bash
sudo bash wsl.sh hamnet YOUR_HAMNET_IP YOUR_HOSTNAME
```

QSO One Headless operates independently and must be stopped or restarted separately.

When performing maintenance:

1. Wait for the active operator to disconnect.
2. Stop HAMNET Relay.
3. Stop QSO One Headless if required.
4. Perform the necessary maintenance.
5. Start QSO One Headless with prewarming enabled.
6. Start HAMNET Relay in HAMNET mode.
7. Verify station readiness and remote authentication.

Preserve your `station.toml`, `.env`, Headless authentication token, authorization database and login key volumes when updating the station.

Do not remove persistent Docker volumes during routine upgrades.

## 📱 Using a WebDV station

Operators can access the station using a desktop browser or a compatible mobile device.

1. Connect to HAMNET through an RF access point or VPN.
2. Open the station's assigned hostname.
3. Request browser authorization if required.
4. Complete OTP enrollment if required by the station.
5. Wait for the station to become available.
6. Confirm your amateur radio licence and diagnostic preferences.
7. Authenticate and connect.
8. Select your preferred network inside QSO One.

| To | In Relay |
| --- | --- |
| Navigate | Click, tap or drag on the display. |
| Type | Click the display before using the keyboard. |
| Listen | Choose **Enable audio** if automatic playback is blocked. |
| Share audio | Select **Mic off** and grant microphone permission. |
| Transmit | Hold QSO One's on-screen PTT button. |
| Stop sharing | Select **Mic on** or hide the tab. |
| Finish | Sign out in QSO One and select **Disconnect**. |

When the session ends, the station automatically disposes of the Android guest and prepares a fresh environment for the next operator.

## 🧪 Local development and testing

For development, troubleshooting or private station testing, HAMNET Relay can also run without publishing the HAMNET operator interface.

Start QSO One Headless first with prewarming enabled.

From the Relay repository, run:

```bash
sudo bash wsl.sh start
```

Open [http://localhost:9443](http://localhost:9443).

After standby is ready, confirm your licence and diagnostic preferences and connect.

Use the QSO One screen to sign in and choose your network.

To stop the local deployment:

```bash
sudo bash wsl.sh stop
```

> [!WARNING]
> The local interface is trusted and does not provide the production HAMNET operator authentication workflow. Keep it restricted to localhost.

See the [Headless deployment guide](HEADLESS.md) for additional configuration options.

## Handling a WebDV enrollment email

Station administrators can issue an offline enrollment file after approving the
operator's browser. Keep the backend running with automatic login enabled.
Verify the callsign, browser reference and destination email with the operator
through a separate trusted channel. Use the **operator's callsign** from the
request, even when the station name has a suffix.

### Local backoffice

With the HAMNET backend running, use a second WSL terminal in this repository.
The console needs Docker access. Run without sudo if your account has it.

```bash
sudo python3 -I tools/backoffice.py
```

Open the **complete private link** printed in the terminal on the station
computer. The console listens on `127.0.0.1:9460` and generates a new access
key on each launch. Anyone holding the link with local access can manage
enrollments. Keep the link private. Never forward this port or add it to
WireProxy. Stop the console with Ctrl+C when finished.

1. Select **Requests** to approve or reject a browser after checking the
   callsign and request code independently. Approval uses the default duration
   in station.toml. Use **Refresh** to retrieve new requests.
2. For an approved browser, paste the 16-character browser reference into
   search. Check the callsign and email destination, then choose **Generate &
   download HTML**. Send the downloaded file over ordinary Internet email.
   Read the full SHA-256 to the operator through a separate trusted channel.
   **Download again** reuses the same file while the page retains it.
   **Replace pending file** invalidates any reply to the previous file.
3. Choose **Awaiting reply**, select the correct browser and upload the
   encrypted `.webdv` attachment within 24 hours. Obtain the 32-character
   fingerprint from the operator's offline page through a separate trusted
   channel. Enter it and select **Verify & import**. The console never fills
   this value from the attachment.
4. Ask the operator to refresh the approved browser and use the next
   authenticator code. Remove unnecessary copies from Downloads and email.
   **Remove automatic login** deletes the saved login and pending enrollment
   for that browser. Browser approval and an already running session remain.

The console does not read or send email. It passes the encrypted attachment
to the existing backend for validation. You can also use the CLI below.

### Issue the offline file

Start in the repository root in WSL. Replace the example values below.
Keep enrollment files in a private folder outside Git.

```bash
tool="$PWD/tools/enroll.sh"
ref=0123456789abcdef
call=CT7AFY
mkdir -p -m 700 "$HOME/webdv-enrollment" && cd "$HOME/webdv-enrollment" &&
  sudo bash "$tool" issue "$ref" "$call" &&
  sudo chown "$(id -u):$(id -g)" "WebDV-$ref.html"
```

Send only `WebDV-0123456789abcdef.html` by ordinary Internet email. Confirm the
full SHA-256 separately before the operator opens it locally, preferably on a
desktop. The operator scans the QR code with a TOTP app such as Google or
Microsoft Authenticator and emails back only the encrypted `.webdv` file.
Never send either file over HAMNET or radio. Never request passwords, QR codes
or authenticator codes.

### Import the encrypted reply within 24 hours

Save the reply in the same private folder. Ask the operator to read the
32-character fingerprint from their offline page through a separate trusted
channel. Never take it from the email or attachment. In the same WSL terminal run

```bash
read -r -p "Verified fingerprint: " fingerprint
sudo bash "$tool" import "$ref" "$ref.webdv" "$fingerprint"
```

After a successful import, ask the operator to refresh the approved browser,
select automatic login and enter a fresh code. Remove unneeded copies of both
files. See the [enrollment guide](enrollment/README.md) for setup and revocation.

## How it works

The browser connects to Relay through nginx. Relay authenticates the operator, claims a prewarmed guest, and forwards display frames, controls and duplex audio through the private Headless API. Headless operates Android and owns the guest lifecycle. Relay never selects a network.

## Development

Run `QSO_SOURCE=/path/to/qso-one-headless python3 -m unittest -v test_headless test_station test_auto_audio test_voice test_wire` with Python 3.11+, aiohttp and cryptography installed. Run `node test_standby.cjs` to check the browser handoff with simulated DOM and WebSockets.

## Maintainer and contact

The HAMNET Relay is developed and maintained by **Luís Pinto (CR7CKE)**.

| Contact | Details |
| --- | --- |
| Name | Luís Pinto |
| Callsign | CR7CKE |
| Winlink Email | cr7cke@winlink.org |
| DMR ID | `2680920` |
| Personal HAMNET VoIP extension | `237370235232` | 
| Personal HOIP extension | `400785` |

For technical questions, feedback, interoperability testing or assistance with deploying an independent bridge, contact the maintainer via HAMNET VoIP, HOIP, Winlink or open an issue in this repository.

## License

HAMNET Relay is an independent project licensed under [AGPL-3.0-only](LICENSE). QSO One is proprietary and distributed separately. This repository includes no APK, Android image, VPN profile or account credentials.
