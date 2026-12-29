# HAMNET Relay

![HAMNET-HOIP Bridge banner](docs/hamnet-relay-banner.png)

**An installable web client for a remote QSO One station.** Open Relay in a browser to see the Android display, operate QSO One with touch or a keyboard, and send microphone audio to the station.

**Experimental station provider** — [Connect Relay to an existing QSO One Headless server or start a local station](HEADLESS.md).

The goal is to let an operator reach the station over HAMNET RF while the server provides QSO One's Internet connection. The operator manages WireGuard and routing outside Relay. This is the first ever **WebDV** system. It was built around **QSO One** today with the architecture to support additional platforms in the future.

## What is WebDV?

We use the term **WebDV** (Web-based Digital Voice) to describe a way of operating an amateur radio digital voice station remotely. The station runs the digital voice software. The operator uses a browser to listen, speak and control it. This functions as the digital counterpart to WebSDR, differing in that it enables remote control of a digital station rather than an analog station managed via digital software.

For example, a radio club can host a QSO One WebDV station on HAMNET, accessible over the RF backbone or a VPN tunnel. Using a 2.4 GHz, 5 GHz, or 6 GHz link, any ham operator can log in and connect to almost any major digital voice mode—AllStarLink, EchoLink, IAX Direct, DMR, System Fusion (YSF/FCS), D-STAR, P25, M17, and NXDN—plus QSO One’s Beacon rooms and remote HF SDR receivers.

## How HAMNET Relay implements WebDV

HAMNET Relay is a self-hosted implementation of WebDV. **QSO One is the first supported digital voice system.** We plan to support other systems in the future.

- **Station owners** run Relay and QSO One on their own server. They manage user access, authentication, network routing, and Internet connectivity for QSO One.
- **Operators** connect to the station over HAMNET using a desktop browser or the **installable Progressive Web App (PWA)**, which can be added installed on any Android or iOS smartphone for a native-like experience. Relay streams the station's display and audio to the client while sending microphone audio and controls back to the station.
- **Dedicated single-operator sessions.** Each station serves one operator at a time—Relay spins up a fresh Android guest instance for each accepted connection and tears it down when the session ends.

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

## Quick start

Follow [station setup](docs/station.md) to prepare a clean, bootable Cuttlefish image with QSO One installed. Start the manager on the Docker host with your local image name and device ID.

```bash
sudo ANDROID_IMAGE=station-clean:v1 CVD_ID=cvd_1-1-1 bash start.sh
```

Open [http://localhost:9443](http://localhost:9443) for local testing. Leave the manager running. Sign in inside QSO One after each cold boot. Refreshing the page starts a new session once the previous connection has ended.

| To | In Relay |
| --- | --- |
| Navigate | Click, tap or drag on the display. Click the display before typing. |
| Listen | Choose **Enable audio** if the browser blocks automatic playback. |
| Share audio | Select **Mic off** and grant permission. Use QSO One's own PTT to talk. |
| Stop sharing | Select **Mic on** or hide the tab. |
| Finish | Sign out in QSO One, then select **Disconnect**. The manager removes the guest. |

Follow the [shutdown instructions](docs/station.md) for your launch method. The manager leaves the old relay-android container alone.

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

```mermaid
flowchart TD
    P[Browser PWA] <-->|HTTP and WebSocket| N[nginx on localhost]
    N <-->|Unix socket| B[Python aiohttp backend]
    B -->|Unix socket| M[Host guest manager]
    M -->|Create and remove| A
    B -->|Launch and navigation via ADB| A[Android guest]
    B <-->|Signaling| C[Cuttlefish]
    P <-->|WebRTC audio, video and input| C
    C <--> A
    A -->|QSO One| S[Upstream services]
```

The Python service checks the guest and coordinates one active session. The browser exchanges media directly with Cuttlefish. A working HTTP status check alone does not establish that the video and audio paths are reachable.

## Development

- [Station setup and troubleshooting](docs/station.md) covers the Docker layout, diagnostic commands and remote deployment requirements.
- [Browser client](web/) contains the PWA, manifest, icons and static asset cache.
- [Session server](station.py) handles WebSocket signaling and input. [Android control](android.py) contains the ADB client and onboarding logic.

Run `python3 -m unittest -v` from the checkout with Python 3.11+ and aiohttp installed. The host manager tests run outside the backend image. The tests cover access checks, session exclusivity, onboarding, navigation, touch mapping and the ADB wire protocol. They use simulated peers. Verify audio, video and input with a real guest separately.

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
