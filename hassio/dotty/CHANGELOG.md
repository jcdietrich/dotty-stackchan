# Changelog

## 0.1.2

- Default `narrative_model` to empty so it inherits `llm_model` (avoiding loading a second model like `qwen3.6:27b-think` into VRAM).

## 0.1.1

- Fix HAOS Supervisor option validation for empty optional URL fields (`tts_openai_url`, `narrative_llm_url`) by changing their schema type from `url?` to `str?`.

## 0.1.0

- Initial Home Assistant App release for Dotty StackChan.
- Bundles `xiaozhi-esp32-server`, `dotty-behaviour`, and the `bridge.py` admin dashboard under `s6-overlay` v3.
- Supports Home Assistant Ingress sidebar access (`/ui`), automatic first-boot ASR/TTS model provisioning into `/data/dotty/models/`, `/share/dotty/` overrides, and optional startup `repo_url` git sync.
