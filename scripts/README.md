# Scripts

Developer and HAOS tooling for Dotty StackChan.

## HAOS packaging & voice staging

- **`sync-haos.sh [--check]`** — mirrors first-party runtime files (`bridge.py`, `bridge/`, `dotty-behaviour/`, `custom-providers/`, `personas/`, `songs/`, `dances.py`) into `hassio/dotty/app/`. Run `--check` in CI or locally to verify parity.
- **`stage-haos-piper-voice.py [--dest /share/piper]`** — downloads or copies Dotty's custom `en_US-bobby-medium` Piper voice (`.onnx` + `.onnx.json`) into HAOS `/share/piper/` and normalizes its metadata JSON (`audio.quality: "medium"` and standard `language` fields) so Home Assistant's `core_piper` add-on loads it cleanly.

## UAT session tooling

Companions to [`docs/uat-runbook.md`](../docs/uat-runbook.md):

- **`uat-capture.sh start|stop [--dry-run]`** — captures service logs and health/perception snapshots into `uat-sessions/<date>/logs/`.
- **`uat-slice.py`** — cuts phone/screen recordings into per-check clips from the session results CSV, using the on-camera sync mark to align wall-clock and video time. Requires `ffmpeg`.
- **`dotty-av-test.sh`** — plays repeatable local TTS prompts through the workstation speakers while a camera records Dotty's visible and audible response; see [`docs/dotty-av-tests.md`](../docs/dotty-av-tests.md).
