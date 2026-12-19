# Dotty StackChan Home Assistant App

Self-hosted voice server (`xiaozhi-esp32-server`), perception/behaviour daemon (`dotty-behaviour`), and admin dashboard (`bridge.py`) packaged as a single slim Home Assistant App for M5Stack StackChan hardware.

## Prerequisites & Hardware Requirements

- **Home Assistant Add-ons:**
  - **Whisper** (`core_whisper`, Wyoming ASR on `core-whisper:10300`) — handles speech-to-text over the internal HAOS network.
  - **Piper** (`core_piper`, Wyoming TTS on `core-piper:10200`) — handles text-to-speech over the internal HAOS network.
  - **Mosquitto broker** (`core_mosquitto`, optional/recommended) — automatically discovered via HA Supervisor `services: ["mqtt:want"]` to expose **Dotty StackChan** as a native Home Assistant device (14 entities: state, Kid/Smart Mode switches, Say text, avatar skin, volume, take photo, stop speaking, connectivity/listening/face/head-pet sensors, last event, and `sensor.dotty_last_response` timestamp + `text` attribute).
- **RAM:** ~200–350 MB RSS for Dotty itself (no local PyTorch, FunASR, `faster-whisper`, or `piper-tts` inside the Dotty container).
- **Architecture:** `amd64` and `aarch64` (arm64).

## Installation

1. Ensure the official Home Assistant **Whisper** (`core_whisper`) and **Piper** (`core_piper`) add-ons are installed and running.
2. *(Optional — custom voice)* To use Dotty's custom `en_US-bobby-medium` Piper voice with `core_piper`, stage the voice files into HAOS `/share/piper/` (normalizing the voice metadata JSON for `wyoming-piper`) and restart `core_piper`:
   ```bash
   python3 scripts/stage-haos-piper-voice.py --dest /share/piper
   ```
3. In Home Assistant, go to **Settings → Apps → App Store → Repositories** (three-dots menu) and add:
   ```
   https://github.com/jcdietrich/dotty-stackchan
   ```
4. Install **Dotty StackChan**.
5. Configure at least:
   - `host_ip`: your HAOS LAN IP reachable by the StackChan ESP32-S3 over WiFi
   - `llm_model`: e.g. `dotty` (or your OpenAI-compatible LLM model name)
   - `llm_api_key`: your LLM / Sweetheart API key (automatically forwarded to `NARRATIVE_API_KEY` for `dotty-behaviour`)
   - `wyoming_asr_host` / `wyoming_asr_port` (defaults: `core-whisper` / `10300`)
   - `wyoming_tts_host` / `wyoming_tts_port` / `wyoming_tts_voice` (defaults: `core-piper` / `10200` / `en_US-bobby-medium`)
6. Start the App and open **Dotty** in the Home Assistant sidebar (Ingress).

## Runtime Architecture

- Single slim `python:3.12-slim` image with baked-in ONNX Runtime SileroVAD (`SileroOnnx` + `silero_vad.onnx`).
- No first-boot model downloads: ASR (`Wyoming` → `core-whisper:10300`) and TTS (`Wyoming` → `core-piper:10200`) are provided by Home Assistant's native Wyoming add-ons.
- All three internal services (`xiaozhi-server`, `dotty-behaviour`, `dotty-bridge`) share one Python 3.12 runtime under `s6-overlay` v3.
- The dashboard status strip (`/ui/status-strip`) and server card (`/ui/host/server`) actively probe both Wyoming add-ons and warn if either is unreachable or if the configured `wyoming_tts_voice` is missing from `core_piper`.

## Pointing StackChan at HAOS

Set your StackChan firmware OTA URL to:
```
http://<HAOS_LAN_IP>:8003/xiaozhi/ota/
```
The OTA response advertises `ws://<HAOS_LAN_IP>:8000/xiaozhi/v1/` and `http://<HAOS_LAN_IP>:8090/api/vision/explain`.

To update an existing StackChan over USB-C without reflashing firmware (NVS partition at `0x9000`, size `0x4000`):
```bash
esptool --chip esp32s3 -p /dev/cu.usbmodem* read-flash 0x9000 0x4000 nvs_partition.bin
python3 nvs_set_ota_url.py nvs_partition.bin http://<HAOS_LAN_IP>:8003/xiaozhi/ota/
esptool --chip esp32s3 -p /dev/cu.usbmodem* --after hard-reset write-flash 0x9000 nvs_partition.bin.modified
```

## Configuration Overrides

- **Custom Xiaozhi YAML:** Place `/share/dotty/.config.yaml` to override the generated Xiaozhi configuration. The App logs a warning on startup and validates YAML safely before applying it.
- **Extra environment variables:** Place `/data/dotty/.env.extra` inside App data to append custom environment variables.
  - **Scheduled bedtime & naptime:** `dotty-behaviour` defaults to privacy sleep during **20:00–08:00** (bedtime) and **14:00–15:00** (naptime) in your configured `tz_name`, returning to sleep after 15 minutes of idle if woken mid-window, and waking silently at window end. Override via `/data/dotty/.env.extra` with `SLEEP_SCHEDULE_ENABLED` (`1`/`0`), `SLEEP_SCHEDULE_WINDOWS` (comma-separated 24h `HH:MM-HH:MM`), `SLEEP_SCHEDULE_WAKE_IDLE_SEC` (default `900`), and `SLEEP_SCHEDULE_TICK_SEC` (default `30`).
- **Live git sync (`repo_url`):** Defaults to empty (`""`) so the App boots deterministically from the image's pre-baked code. Set `repo_url` to a GitHub repository URL only if you intentionally want startup `git pull` overrides.

## Upgrading from v0.1.x

Deprecated v0.1.x options (`asr_module`, `tts_module`, `piper_voice`, `tts_openai_*`, `whisper_compute_type`) remain accepted in `config.yaml` as optional strings so Home Assistant Supervisor migrates existing installations cleanly. On startup, `options_to_config.py` automatically coerces legacy ASR/TTS values to `Wyoming` and logs a notice.

## Security & Network Notes

- **Dashboard (`8081/tcp`):** Disabled on the LAN by default (`null`) so access is authenticated exclusively through Home Assistant Ingress.
- **Trusted LAN ports (`8000`, `8003`, `8090`):** These ports serve StackChan hardware on your local WiFi network and **must not be exposed to the public internet**. `/xiaozhi/admin/*` on `:8003` is automatically protected by a persisted `DOTTY_ADMIN_TOKEN` shared across all three internal services.
- **Perception relay note:** `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` relays firmware perception events (`state_changed`, `face_detected`, `head_pet_started`, etc.) to `dotty-behaviour` (required for `SleepScheduler`, `SleepDreamer`, and other ambient consumers). On deployments without an appearance-bearing household roster, set `FACE_GREET_TEXT=""` in `/data/dotty/.env.extra` if you want `xiaozhi-server` to be the sole owner of bare `"Hi!"` greetings.
