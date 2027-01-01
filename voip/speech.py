"""Shared offline IVR voice settings for playback and telephone recordings."""
import argparse
import subprocess

VOICES = {"en": "en-gb", "pt": "pt-pt"}
DEFAULT_WPM = 135


def speed(value):
    wpm = int(value)
    if not 80 <= wpm <= 250:
        raise argparse.ArgumentTypeError("Choose 80 to 250 words per minute")
    return wpm


def add_options(parser):
    parser.add_argument("--lang", choices=VOICES, default="en")
    parser.add_argument("--wpm", type=speed, default=DEFAULT_WPM,
                        help="Speech speed in words per minute (default 135)")


def speak(text, lang, wpm, *, wav=False):
    args = ["espeak-ng", "-v", VOICES[lang], "-s", str(wpm), "-b", "1", "--stdin"]
    if wav:
        args.append("--stdout")
    return subprocess.run(args, input=text.encode("utf-8"), check=True,
                          stdout=subprocess.PIPE if wav else None).stdout
