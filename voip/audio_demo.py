"""Offline audio regression using synthetic credentials. No network, microphone or RF."""
import argparse
from array import array
import math
import shutil
import subprocess
import sys
import wave

from voip.ivr import Call
from voip.speech import add_options, load_voice
from voip.routes import demo_routes
from voip.prompts import LINES, phrase

RATE = 8000
ROWS = (697, 770, 852, 941)
COLS = (1209, 1336, 1477)
KEYS = "123456789*0#"


def ffmpeg(*args, data=None):
    cmd = ["ffmpeg", "-v", "error", *args, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"]
    return subprocess.run(cmd, input=data, stdout=subprocess.PIPE, check=True).stdout


def speech(event, lang, render):
    wav = render(phrase(event, lang))
    pcm = ffmpeg("-f", "wav", "-i", "-", data=wav)
    if len(pcm) < 1600 or not any(pcm):
        raise RuntimeError("Missing speech for " + event)
    return pcm


def samples(frequency, count):
    return [math.sin(math.tau * frequency * i / RATE) for i in range(count)]


def tone(*frequencies):
    signal = array("h", (int(4500 * sum(frame)) for frame in
                         zip(*(samples(f, 800) for f in frequencies))))
    if sys.byteorder != "little":
        signal.byteswap()
    return signal.tobytes()


def waiting_second():
    """One soft click per second of caller-only connection wait, 8 kHz PCM."""
    pcm = array("h", [0]) * RATE
    # Short damped impulse with a rounded attack, well below keypad level.
    for i in range(RATE // 25):
        t = i / RATE
        attack = 1 - math.exp(-t / .0007)
        sound = math.sin(math.tau * 960 * t) + .42 * math.sin(math.tau * 2250 * t)
        pcm[i] = round(4400 * attack * math.exp(-t / .005) * sound)
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()


def detect(pcm):
    # Fixed 100 ms aligned test bursts only. Not a live DTMF receiver.
    values = array("h")
    values.frombytes(pcm)
    if sys.byteorder != "little":
        values.byteswap()

    def peak(bank):
        scores = [abs(sum(a*b for a, b in zip(values, samples(f, len(values))))) for f in bank]
        if max(scores) < 500000 or max(scores) < 4 * sorted(scores)[-2]:
            raise RuntimeError("Indistinct keypad tone")
        return scores.index(max(scores))
    return KEYS[3 * peak(ROWS) + peak(COLS)]


def telephone(pcm):
    # G.711 mu-law encode/decode round trip at 8 kHz.
    raw = ("-ar", "8000", "-ac", "1", "-i", "-")
    encoded = subprocess.run(["ffmpeg", "-v", "error", "-f", "s16le", *raw,
                              "-f", "mulaw", "-"], input=pcm, stdout=subprocess.PIPE, check=True).stdout
    return ffmpeg("-f", "mulaw", *raw, data=encoded)


def simulate(catalog, external=False):
    output = bytearray()
    checks = []
    bursts = [tone(ROWS[i // 3], COLS[i % 3]) for i in range(len(KEYS))]
    keypad = telephone(b"".join(bursts))
    routes = demo_routes()
    call = Call(lambda i, c: b"demo" if (i, c) == ("237370235232", "123456") else None,
                routes, trusted_number=None if external else "237370235232",
                clock=lambda: len(output) / (2 * RATE))

    def pause(ms):
        output.extend(bytes(ms * 16))

    def say(event):
        output.extend(catalog[event])
        pause(500)
        if event == "connecting":
            # Simulate six seconds of station setup without sleeping.
            output.extend(waiting_second() * 6)

    def dial(keys, expected):
        for key in keys:
            index = KEYS.index(key)
            burst = bursts[index]
            checks.append((len(output), key))
            output.extend(burst)
            pause(100)
            event = call.digit(detect(keypad[index*1600:(index+1)*1600]))
            if event and event in catalog:
                say("talkgroup" if event == "destination" and call.network == "dmr" else event)
        if event != expected:
            raise RuntimeError(f"Expected {expected}, got {event}")

    say("welcome")
    say(call.phase)
    if external:
        dial("237370235232#", "code")
    dial("123456", "consent")
    dial("1", "network")
    dial("1", "destination")
    dial("268401#", "connecting")
    say(call.connected(268401))
    dial("*9", "preparing_ptt")
    # The demo supplies synthetic station acknowledgements and a local cue.
    output.extend(tone(880))
    say(call.prepared(268401))
    dial("9", "pressing")
    say(call.pressed())
    pause(1000)
    dial("#", "releasing")
    if call.released() != "receiving":
        raise RuntimeError("Release failed")
    say("released")
    dial("*3", "disconnecting")
    say(call.disconnected())
    dial("2", "destination")
    dial("1234#", "connecting")
    say(call.connected("1234"))
    dial("*3", "disconnecting")
    say(call.disconnected())
    say(call.close())
    decoded = telephone(bytes(output))
    if len(decoded) != len(output) or any(detect(decoded[i:i+1600]) != key for i, key in checks):
        raise RuntimeError("Telephone codec validation failed")
    print("External" if external else "Native", len(checks), "tones verified", round(len(decoded)/16000, 1), "seconds")
    return decoded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    add_options(parser)
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        parser.error("Install FFmpeg to render the simulated call")
    render = load_voice(parser, args)
    catalog = {name: speech(name, args.lang, render) for name in LINES}
    print(len(catalog), args.lang, "Piper prompts rendered at length scale", args.length_scale)
    simulate(catalog, external=True)
    recording = simulate(catalog)
    with wave.open(args.output, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes(recording)


if __name__ == "__main__":
    main()
