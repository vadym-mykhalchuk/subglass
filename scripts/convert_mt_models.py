# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["ctranslate2>=4.5", "huggingface-hub", "sentencepiece", "torch", "transformers<5"]
# ///
"""Convert a Hugging Face translation model to CTranslate2 INT8 for `assets/models_manifest.json`.

    uv run scripts/convert_mt_models.py Helsinki-NLP/opus-mt-en-uk --out dist-models

Runs in its own throw-away environment: the application itself never needs torch or transformers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

SUPPORTED = {
    "Helsinki-NLP/opus-mt-en-uk": ("opus-mt-en-uk-ct2-int8", ["source.spm", "target.spm"]),
    "facebook/nllb-200-distilled-600M": (
        "nllb-200-distilled-600M-ct2-int8",
        ["sentencepiece.bpe.model"],
    ),
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=SUPPORTED)
    parser.add_argument("--revision", help="commit to convert; default: the newest one")
    parser.add_argument("--out", type=Path, default=Path("dist-models"))
    args = parser.parse_args()

    name, tokenizers = SUPPORTED[args.model]
    revision = args.revision or HfApi().model_info(args.model).sha
    target = args.out / name
    subprocess.run(
        [
            "ct2-transformers-converter",
            *("--model", args.model),
            *("--revision", revision),
            *("--quantization", "int8"),
            *("--output_dir", str(target)),
            "--force",
        ],
        check=True,
    )
    for file in tokenizers:
        shutil.copy(hf_hub_download(args.model, file, revision=revision), target / file)

    files = {
        path.name: {"size": path.stat().st_size, "sha256": _sha256(path)}
        for path in sorted(target.iterdir())
    }
    print(json.dumps({name: {"source": f"{args.model}@{revision}", "files": files}}, indent=2))


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


if __name__ == "__main__":
    main()
