"""Local Piper speech for the keypad and telephone demos."""
import argparse
import io
import json
from pathlib import Path
import subprocess
import wave

VOICES = {"en": "en_GB-alba-medium", "pt": "pt_PT-tugão-medium"}
DEFAULT_LENGTH = 1.22


def length(value):
    scale = float(value)
    if not 0.8 <= scale <= 1.5:
        raise argparse.ArgumentTypeError("Choose a length scale between 0.8 and 1.5")
    return scale


def add_options(parser):
    parser.add_argument("--lang", choices=VOICES, default="en")
    parser.add_argument("--model", type=Path, help="Local Piper .onnx voice with adjacent .onnx.json")
    parser.add_argument("--length-scale", type=length, default=DEFAULT_LENGTH,
                        help="Higher is slower (default 1.22)")


def load_voice(parser, args):
    model = args.model or Path("voices") / (VOICES[args.lang] + ".onnx")
    if not model.is_file() or not Path(str(model) + ".json").is_file():
        parser.error(f"Missing {model} or its .json config. See docs/voip-gateway.md")
    try:
        from onnxruntime import InferenceSession, SessionOptions
        from piper_tts import PiperConfig, PiperVoice, SynthesisConfig
    except ImportError as exc:
        parser.error(f"Install the demo dependencies in voip/requirements.txt ({exc})")
    # Avoid a thread per physical host core on shared station machines.
    options = SessionOptions()
    options.intra_op_num_threads = 2
    with open(str(model) + ".json", encoding="utf-8") as file:
        settings = PiperConfig.from_dict(json.load(file))
    session = InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    voice = PiperVoice(session=session, config=settings)
    config = SynthesisConfig(length_scale=args.length_scale, sentence_silence=0.18,
                             volume=0.8)

    def render(text):
        output = io.BytesIO()
        with wave.open(output, "wb") as stream:
            voice.synthesize_wav(text, stream, syn_config=config)
        return output.getvalue()

    return render


def play(wav):
    subprocess.run(["ffplay", "-v", "error", "-nodisp", "-autoexit", "-i", "-"],
                   input=wav, check=True)
