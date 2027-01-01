"""Generate private, fixed 8 kHz prompts once at image build time."""
import argparse
from pathlib import Path
import subprocess

from voip.prompts import LINES, phrase
from voip.speech import add_options, load_voice


def main():
    parser = argparse.ArgumentParser()
    add_options(parser)
    args = parser.parse_args()
    render = load_voice(parser, args)
    output = Path("prompts")
    output.mkdir(exist_ok=True)
    for name in LINES:
        wav = render(phrase(name, args.lang))
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-f", "wav", "-i", "-",
                              "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             input=wav, stdout=subprocess.PIPE, check=True).stdout
        if not any(pcm) or len(pcm) > (3 if name == "ready_ptt" else 40) * 16000:
            raise ValueError(f"Check prompt duration or silence for {name}")
        (output / name).write_bytes(pcm)


if __name__ == "__main__":
    main()
