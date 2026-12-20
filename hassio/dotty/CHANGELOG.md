# Changelog

## 0.4.0

- **Retire overlapping services & custom loops (Part C):**
  - Remove `bridge.py`, `bridge/`, the `dotty-bridge` s6 service, port `8081`, and HA Ingress in favor of the native Home Assistant **Dotty StackChan** MQTT Discovery device (drops the App from 3 Python processes to 2: `xiaozhi-server` + `dotty-behaviour`).
  - Remove custom `SleepScheduler` (`dotty-behaviour/consumers/sleep_scheduler.py`) in favor of standard Home Assistant automations on `select.dotty_state`.
  - Remove custom `wttr.in` weather and `gws` Google Calendar polling (`dotty-behaviour/calendar_/` and `routes/calendar.py`) in favor of Home Assistant's native Weather and Calendar integrations.
  - Add ready-to-paste Lovelace card and bedtime/naptime automation YAML examples to `DOCS.md`.

## 0.3.0

- **Native Home Assistant Device via MQTT Discovery (Part B):**
  - Declare `services: ["mqtt:want"]` in `config.yaml` and auto-discover `core_mosquitto` credentials via the HAOS Supervisor `/services/mqtt` API (with optional `mqtt_*` override options).
  - Add `dotty-behaviour/consumers/ha_mqtt.py` exposing **Dotty StackChan** with 14 native HA entities: `select.dotty_state`, `switch.dotty_kid_mode`, `switch.dotty_smart_mode`, `text.dotty_say`, `select.dotty_avatar_skin`, `number.dotty_volume`, `button.dotty_take_photo`, `button.dotty_abort`, `binary_sensor.dotty_connected`, `binary_sensor.dotty_listening`, `binary_sensor.dotty_face_detected`, `binary_sensor.dotty_head_petted`, `sensor.dotty_last_event`, and `sensor.dotty_last_response` (`device_class: timestamp` with full response in the `text` attribute).
  - Relay `voice_turn` events from `custom-providers/openai_compat/openai_compat.py` to `dotty-behaviour` so `sensor.dotty_last_response` updates live on every voice reply and `say` command.

## 0.2.2

- Fix `SileroOnnx` VAD to decode incoming Opus packets to 16 kHz PCM via `opuslib_next.Decoder(16000, 1)` before running ONNX SileroVAD (matching upstream `silero.py`), fixing mic staying open without detecting end of speech.

## 0.2.1

- Pin `mcp>=1.6,<2` in `xiaozhi-requirements.txt` so upstream `xiaozhi-esp32-server v0.9.3`'s `streamablehttp_client` import works cleanly on Python 3.12.

## 0.2.0

- **Slim HAOS-native runtime:** Rebase `Dockerfile.base` onto `python:3.12-slim` with a single shared Python 3.12 environment (removing PyTorch, FunASR, `faster-whisper`, `piper-tts`, `scipy`, `mido`, `fluidsynth`, `fluid-soundfont-gm`, and the dual Python 3.10/3.12 split).
- **Wyoming TTS offload:** Add `custom-providers/tts/wyoming_tts.py` to synthesize speech via Home Assistant's `core_piper` add-on (`core-piper:10200`) with pure-stdlib streaming resampling, 60 ms Opus framing, immediate barge-in abort, and explicit missing-voice errors. Add `wyoming_tts_host`, `wyoming_tts_port`, and `wyoming_tts_voice` App options plus `scripts/stage-haos-piper-voice.py` for staging `en_US-bobby-medium` into `/share/piper/`.
- **ONNX Runtime VAD:** Add `custom-providers/vad/silero_onnx.py` using baked-in `silero_vad.onnx` (`v5.1.2`) without PyTorch.
- **Dashboard Wyoming health:** Actively probe `core-whisper` and `core-piper` (including voice availability) in `/ui/status-strip` and `/ui/host/server`.
- **Deterministic image boot:** Default `repo_url` to empty (`""`) and turn `fetch_models.sh` into a no-op notice stub. Legacy v0.1.x ASR/TTS options are preserved as optional fields and coerced to `Wyoming` on startup.
- **Non-HAOS cleanup:** Remove obsolete standalone Docker Compose stacks, `dotty-pi` / `dotty-pi-ext`, legacy local ASR/TTS providers, MIDI synthesis, and standalone deployment scripts/docs.

## 0.1.6

- Add `Wyoming` ASR provider (`custom-providers/asr/wyoming_asr.py`) to reuse Home Assistant's `core_whisper` add-on (`core-whisper:10300`) over the Wyoming TCP protocol with zero local ASR model RAM in Dotty. Add `wyoming_asr_host` and `wyoming_asr_port` App options.

## 0.1.3

- Fix Home Assistant Ingress 404 (`{"detail":"Not Found"}`): remove leading-slash `ingress_entry: /ui` (which caused HA Supervisor to send `//ui`), accept both `/ui` and `/ui/` without host-relative redirects, and normalize repeated leading slashes in `IngressRewriteMiddleware`.

## 0.1.2

- Default `narrative_model` to empty so it inherits `llm_model` (avoiding loading a second model like `qwen3.6:27b-think` into VRAM).

## 0.1.1

- Fix HAOS Supervisor option validation for empty optional URL fields (`tts_openai_url`, `narrative_llm_url`) by changing their schema type from `url?` to `str?`.

## 0.1.0

- Initial Home Assistant App release for Dotty StackChan.
- Bundles `xiaozhi-esp32-server`, `dotty-behaviour`, and the `bridge.py` admin dashboard under `s6-overlay` v3.
- Supports Home Assistant Ingress sidebar access (`/ui`), automatic first-boot ASR/TTS model provisioning into `/data/dotty/models/`, `/share/dotty/` overrides, and optional startup `repo_url` git sync.
