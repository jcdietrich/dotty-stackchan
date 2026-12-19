# Dotty StackChan Home Assistant App

Self-hosted voice server (`xiaozhi-esp32-server`), perception/behaviour daemon (`dotty-behaviour`), and admin dashboard (`bridge.py`) packaged as a single Home Assistant App for M5Stack StackChan hardware.

## Hardware Requirements

- **RAM:** Minimum **4 GB** recommended on HAOS when running local `FunASR` (SenseVoiceSmall + SileroVAD + Piper TTS + 3 Python services). If you already run Home Assistant's **Whisper** add-on (`core_whisper`), set `asr_module: Wyoming` (default host `core-whisper`, port `10300`) to reuse it over the internal HAOS network with zero extra ASR RAM in Dotty.
- **Architecture:** `amd64` and `aarch64` (arm64).

## Installation

1. In Home Assistant, go to **Settings → Apps → App Store → Repositories** (three-dots menu).
2. Add repository URL:
   ```
   https://github.com/jcdietrich/dotty-stackchan
   ```
3. Install **Dotty StackChan**.
4. Configure at least `host_ip` (your HAOS LAN IP reachable by the StackChan ESP32-S3 over WiFi), `llm_model: dotty` (so Sweetheart Core routes to `DottyFSMAgent` and Dotty's memory), and `llm_api_key` (your `SWEETHEART_API_KEY`; automatically forwarded to `NARRATIVE_API_KEY` for `dotty-behaviour`). `llm_url` defaults to `http://<host_ip>:11434/v1` when left blank.
5. Start the App and open **Dotty** in the Home Assistant sidebar (Ingress).

## First-Boot Model Provisioning

- On first boot, the dashboard (`:8081` via Ingress) and behaviour daemon (`:8090`) start immediately.
- `xiaozhi-server` automatically downloads missing weights for your selected ASR (`SenseVoiceSmall` or `whisper-small.en-ct2`) and `LocalPiper` voice into `/data/dotty/models/` before opening ports `8000`/`8003`. Watch the App logs during the initial ~1–3 minute download.
- Custom Piper voices not hosted in `rhasspy/piper-voices` (such as `en_US-bobby-medium`) automatically fall back to the `piper-voices` GitHub Release on `jcdietrich/dotty-stackchan`.
- To supply custom or pre-downloaded weights without downloading, place them under `/share/dotty/models/<SenseVoiceSmall|piper|whisper-small.en-ct2>/`. Each subdirectory overrides independently without touching baked-in `SileroVAD`.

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
- **Live git sync (`repo_url`):** Defaults to `https://github.com/jcdietrich/dotty-stackchan` to fetch the latest code into `/app` on every restart (including `fetch_models.sh` updates). Boot fails open to pre-baked code if offline or unreachable.

## Security & Network Notes

- **Dashboard (`8081/tcp`):** Disabled on the LAN by default (`null`) so access is authenticated exclusively through Home Assistant Ingress.
- **Trusted LAN ports (`8000`, `8003`, `8090`):** These ports serve StackChan hardware on your local WiFi network and **must not be exposed to the public internet**. `/xiaozhi/admin/*` on `:8003` is automatically protected by a persisted `DOTTY_ADMIN_TOKEN` shared across all three internal services.
- **Perception relay note:** `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` relays firmware perception events (`state_changed`, `face_detected`, `head_pet_started`, etc.) to `dotty-behaviour` (required for `SleepScheduler`, `SleepDreamer`, and other ambient consumers). On deployments without an appearance-bearing household roster, set `FACE_GREET_TEXT=""` in `/data/dotty/.env.extra` if you want `xiaozhi-server` to be the sole owner of bare `"Hi!"` greetings.
