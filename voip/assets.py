"""Install one pinned voice into the disposable prompt build stage."""
from hashlib import sha256
from pathlib import Path
import sys
from urllib.parse import quote
from urllib.request import urlopen

from voip.speech import VOICES

HASHES = {
    "en": ("1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7",
           "ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b"),
    "pt": ("f90d87efaa88ba0d24018f7e74a0ea3feeddeb407bf46332322a3824e9451219",
           "511b014b3baeeb7dabc0c96b35ebdc1a039e9436f6912ec94cd85e6a7a6a533e"),
}


def install(lang):
    voice = VOICES[lang]
    locale, name, quality = voice.split("-")
    root = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    Path("voices").mkdir(exist_ok=True)
    for ext, digest in zip((".onnx", ".onnx.json"), HASHES[lang], strict=True):
        filename = voice + ext
        with urlopen(root + quote(f"{lang}/{locale}/{name}/{quality}/{filename}"), timeout=120) as r:
            data = r.read(70_000_000)
        if sha256(data).hexdigest() != digest:
            raise ValueError("Unexpected voice asset")
        (Path("voices") / filename).write_bytes(data)


if __name__ == "__main__":
    install(sys.argv[1])
