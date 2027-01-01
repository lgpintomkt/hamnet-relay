# Telephone gateway development preview

This branch implements the keypad controller, enrollment binding and a local
simulator. It does not register with a PBX or route live audio yet. Leave
`[voip].enabled = false` on the live station.

## Try a simulated call

Run from the checkout with Python 3.11+, aiohttp and cryptography installed.
The simulator uses no station credentials, network or audio input. Never
enter a real authenticator code. Add `--speak` to use local Piper speech (see below) and `--lang pt` for Portuguese.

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
Headless SDK via `voip.gateway.bind_sdk(base, token)`, and a media
callback. Only pass trusted_number from an authenticated native PBX route.
Pass no number on external trunks. Never log DTMF. Use the private SIP
password file on the telephony service only. The SIP settings in the
example are reserved for the upcoming adapter.

## Network keys

After consent, choose a network. The matching Headless branch must advertise
its route with PTT enabled. Set HEADLESS_NETWORKS=1 on the staging backend.
The keypad is fixed across accounts. Press # to hear the current menu or
dial directly. The browser shows the keys under Telephone access. End the
destination with #. The gateway checks station capabilities, without trying
to infer a user's saved networks from the first registration prompt.
Headless can defer an optional registration once on selection. A persistent
setup request or required login needs attention in the web app.

Only DMR has a provider step. The simulator accepts all of these keys.
Live DMR dispatch currently supports only 1 for BrandMeister.

| Key | DMR provider | Key | DMR provider |
| --- | --- | --- | --- |
| 1 | BrandMeister | 7 | DMR+ |
| 2 | TGIF | 8 | ADN Systems |
| 3 | HamThings | 9 | BC-TRBO NextGen |
| 4 | System X | 01 | DVSPh Network |
| 5 | AmComm | 02 | Custom server |
| 6 | VKDMR | 03 | FreeDMR |

Press * to go back one provider menu level. The main network keys are fixed.

| Key | Network | Destination |
| --- | --- | --- |
| 1 | DMR | Visible group |
| 2 | EchoLink | Node or shortcut |
| 3 | AllStarLink | Node |
| 4 | YSF | Room number or shortcut |
| 5 | D-STAR | Reflector shortcut |
| 6 | M17 | Reflector shortcut |
| 7 | P25 | Talkgroup |
| 8 | NXDN | Talkgroup |
| 9 | IAX Direct | Saved profile shortcut |
| 0 | Beacon | Room number or shortcut |
| * | IRLP if available | Node |

For a named destination, configure a shortcut in station.toml matching the
exact visible label. For example, with the following entry dial 6 then 42#.

```toml
[voip.destinations.m17]
"42" = "M17-TEST A"
```

This is an illustrative name. A shortcut takes priority over direct input.
No server password or dial string belongs in this table. Unconfigured networks
can return NETWORK_SETUP_REQUIRED. Keep external calls disabled until APK checks,
trunk identity, DTMF privacy, revocation during calls and release on media loss
have been tested. See NETWORKS.md in the Headless feature branch.

Pass an async menu(call) to gateway.connect for in-session switching.
On *3, return from media with the call in disconnecting state. After
confirmed hangup the gateway returns to the network menu, holding the
station lock. Feed digits through call.digit until connecting or closed
and return from menu. The SDK keeps the lease and audio stream until
the caller exits. Cancel the runner on SIP loss or timeout.

## Listen to a simulated call

Both demos use [Piper](https://github.com/OHF-Voice/piper1-gpl) offline.
The default voices are Alba for British English and Tugão for European
Portuguese. A length scale of 1.22 slows down the model's natural delivery.
Increase it to 1.3 for slower speech. The keypad and PTT timers are unchanged.

Use a development virtual environment with the Relay Python dependencies.
Install FFmpeg including ffplay for interactive playback. From the repository
root, download the voices once. Each model needs its adjacent JSON file.

```bash
python3 -m pip install -r voip/requirements.txt
mkdir -p voices
python3 -m piper_tts.download_voices --data-dir voices en_GB-alba-medium
for suffix in onnx onnx.json; do
  curl -fL "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_PT/tug%C3%A3o/medium/pt_PT-tug%C3%A3o-medium.$suffix" -o "voices/pt_PT-tugão-medium.$suffix"
done
python3 -m voip.audio_demo hamnet-ivr-demo.wav
python3 -m voip.audio_demo --lang pt hamnet-ivr-pt.wav
python3 -m voip.demo --speak --length-scale 1.3
```

Use `--model path/to/voice.onnx` for another local voice. Match the prompt
language with `--lang en` or `--lang pt`. The text-only demo needs no voice
dependencies. Models and recordings stay out of version control.

The recording command renders the chosen catalog offline, runs both native and external
dummy callers, then saves the native caller's mix as mono 8 kHz PCM after a
G.711 mu-law round trip. The recording includes synthetic test digits and a switch from DMR to EchoLink.
The test decodes aligned bursts, so it does not exercise RTP event timing,
live tone detection or packet loss. It simulates station acknowledgements,
including the PTT cue. No microphone, SIP account, Android guest or radio is used.
FFmpeg converts the recorded audio to telephone format.
