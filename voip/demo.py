"""Local keypad simulator with a dummy identity. No SIP, station or microphone."""
import argparse
import shutil

from voip.ivr import Call
from voip.routes import demo_routes
from voip.prompts import phrase
from voip.speech import add_options, load_voice, play


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--external", action="store_true")
    add_options(parser)
    parser.add_argument("--speak", action="store_true", help="Play local Piper speech")
    args = parser.parse_args()
    if args.speak and not shutil.which("ffplay"):
        parser.error("Install ffplay for speech, or omit --speak")
    render = load_voice(parser, args) if args.speak else None
    print("OFFLINE DEMO ONLY. Use ID 237370235232 and test code 123456. Never enter real codes.")
    def verify(identifier, value):
        return b"demo" if (identifier, value) == ("237370235232", "123456") else None

    routes = demo_routes()
    call = Call(verify, routes, trusted_number=None if args.external else "237370235232")

    def say(event):
        if event == "destination" and call.network == "dmr":
            event = "talkgroup"
        text = phrase(event, args.lang)
        if event == "status":
            text = call.network + ", " + " ".join(str(call.group))
        print(text)
        if event in ("provider", "more"):
            print(phrase(event + "_help", args.lang))
        if render:
            play(render(text))

    say("welcome")
    say(call.phase)
    while call.phase != "closed":
        try:
            keys = input("DTMF (q quits)> ").strip()
        except EOFError:
            break
        if keys == "q":
            break
        for key in keys:
            event = call.digit(key)
            if not event:
                continue
            if event == "preparing_ptt":
                event = call.prepared(call.group)
            elif event == "pressing":
                event = call.pressed()
            elif event == "releasing":
                event = "released" if call.released() == "receiving" else "closed"
            elif event == "connecting":
                say(event)
                event = call.connected(call.group)
            elif event == "disconnecting":
                say(event)
                event = call.disconnected()
            say(event)


if __name__ == "__main__":
    main()
