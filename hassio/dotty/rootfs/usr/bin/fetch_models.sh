#!/usr/bin/env bash
# Slim HAOS v0.2.0: ASR (core_whisper) and TTS (core_piper) run in Home Assistant's
# native Wyoming add-ons, and silero_vad.onnx is baked into the base image.
set -euo pipefail
echo "Wyoming ASR/TTS active (core_whisper / core_piper); no local model downloads required."
