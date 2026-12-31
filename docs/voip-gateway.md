# Telephone gateway development preview

This branch implements the keypad controller, enrollment binding and a local
simulator. It does not register with a PBX or route live audio yet. Leave
`[voip].enabled = false` on the live station.

## Try a simulated call

Run from the checkout with Python 3.11+, aiohttp and cryptography installed.
The simulator uses no station credentials, network or audio input. Never
enter a real authenticator code. Add `--speak` to use a local espeak-ng
installation and `--lang pt` for Portuguese.

```bash
python3 -m voip.demo
python3 -m voip.demo --external
```

Enter one line per step. On an external call start with `237370235232#`.
A native call starts with the test code.

| Keys | Action |
| --- | --- |
| 123456 | Dummy authenticator code for this demo only |
| 1 | Confirm licensed operation and exclude account details from diagnostics |
| 1 | DMR |
| 1 | BrandMeister |
| 268401# | Select a simulated group |
| *99 | Simulate PTT |
| # | Return to listening |
| *3 | Disconnect the group |
| q | Exit |

For real timing, *9 requests a group-bound preflight. Wait for readiness
before the last 9. Early digits are discarded. Hash cancels preparation
or requests release. Only an acknowledged press starts the transmit timer.
A future transport must poll tick independently, discard duplicate RTP events,
cancel media on hangup, and never send IVR prompts or keypad tones to radio.

## Enrollment and interfaces

On a staging HAMNET listener, set enabled and the station number in the
example VoIP section and enable RELAY_AUTO_LOGIN with remembered approvals.
Under Telephone access, an approved browser with a saved enrollment can link
or unlink its callsign. One linked enrollment per callsign shares the browser
TOTP replay counter and lockout. Expiry, deletion or replacement removes
the link. No new public telephone authentication endpoint is exposed.

The Relay-side runner expects the station's shared busy lock, the matching
Headless SDK serve_dmr bound to its private URL and token, and a media
callback. Only pass trusted_number from an authenticated native PBX route.
Pass no number on external trunks. Never log DTMF. Use the private SIP
password file on the telephony service only. The SIP settings in the
example are reserved for the upcoming adapter.

The matching Headless branch advertises radio_routes. Currently only
visible BrandMeister group rows are supported. Keep external calls disabled
until trunk identity, DTMF privacy, revocation during calls and release on
media loss have been tested.
