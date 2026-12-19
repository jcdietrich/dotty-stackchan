#!/usr/bin/env python3
"""Stage Dotty's custom Piper voice into HAOS /share/piper/ with normalized metadata.

`core_piper` (wyoming-piper) loads custom voices from `/share/piper/*.onnx` +
`*.onnx.json` and expects standard `audio.quality` and `language` metadata keys.
Custom-trained checkpoints (like `en_US-bobby-medium`) often have
`audio.quality = "training_folder"` and a minimal `language` dict.
"""

from __future__ import annotations

import argparse
import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_VOICE = "en_US-bobby-medium"
DEFAULT_RELEASE_BASE = (
    "https://github.com/jcdietrich/dotty-stackchan/releases/download/piper-voices"
)


def normalize_voice_metadata(meta: dict[str, Any], voice_name: str = DEFAULT_VOICE) -> dict[str, Any]:
    """Return a copy of Piper .onnx.json normalized for wyoming-piper discovery."""
    out = json.loads(json.dumps(meta))
    parts = voice_name.split("-")
    locale = parts[0] if parts else "en_US"
    dataset = parts[1] if len(parts) > 1 else "bobby"
    quality = parts[2] if len(parts) > 2 else "medium"
    family = locale.split("_")[0] if "_" in locale else "en"
    region = locale.split("_")[1] if "_" in locale else "US"

    audio = dict(out.get("audio") or {})
    if audio.get("quality") in (None, "", "training_folder"):
        audio["quality"] = quality
    out["audio"] = audio

    lang = dict(out.get("language") or {})
    lang.setdefault("code", locale)
    lang.setdefault("family", family)
    lang.setdefault("region", region)
    lang.setdefault("name_native", "English" if family == "en" else family)
    lang.setdefault("name_english", "English" if family == "en" else family)
    lang.setdefault("country_english", "United States" if region == "US" else region)
    out["language"] = lang

    if not out.get("dataset"):
        out["dataset"] = dataset
    return out


def stage_voice(
    dest_dir: Path,
    voice_name: str = DEFAULT_VOICE,
    source_dir: Path | None = None,
    release_base: str = DEFAULT_RELEASE_BASE,
) -> tuple[Path, Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    onnx_name = f"{voice_name}.onnx"
    json_name = f"{voice_name}.onnx.json"
    dest_onnx = dest_dir / onnx_name
    dest_json = dest_dir / json_name

    if source_dir is not None and (source_dir / onnx_name).is_file():
        shutil.copy2(source_dir / onnx_name, dest_onnx)
    else:
        urllib.request.urlretrieve(f"{release_base}/{onnx_name}", dest_onnx)

    if source_dir is not None and (source_dir / json_name).is_file():
        raw_meta = json.loads((source_dir / json_name).read_text(encoding="utf-8"))
    else:
        with urllib.request.urlopen(f"{release_base}/{json_name}", timeout=30) as resp:
            raw_meta = json.loads(resp.read().decode("utf-8"))

    normalized = normalize_voice_metadata(raw_meta, voice_name)
    dest_json.write_text(json.dumps(normalized, indent=2) + "\n", encoding="utf-8")
    return dest_onnx, dest_json


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=Path("/share/piper"))
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--source-dir", type=Path, default=None)
    parser.add_argument("--release-base", default=DEFAULT_RELEASE_BASE)
    args = parser.parse_args()
    onnx_path, json_path = stage_voice(
        args.dest, args.voice, args.source_dir, args.release_base
    )
    print(f"Staged {onnx_path} and normalized {json_path}")


if __name__ == "__main__":
    main()
