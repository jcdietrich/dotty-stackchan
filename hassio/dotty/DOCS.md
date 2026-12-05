# Dotty StackChan Home Assistant App

Self-hosted voice server (`xiaozhi-esp32-server`), perception/behaviour daemon (`dotty-behaviour`), and admin dashboard (`bridge.py`) packaged as a single Home Assistant App for M5Stack StackChan hardware.

## Hardware Requirements

- **RAM:** Minimum **4 GB** recommended on HAOS (SenseVoiceSmall ASR + SileroVAD + Piper TTS + 3 Python services).
- **Architecture:** `amd64` and `aarch64` (arm64).

## Installation

1. In Home Assistant, go to **Settings → Apps → App Store → Repositories** (three-dots menu).
2. Add repository URL:
   ```
   https://github.com/jcdietrich/dotty-stackchan
   ```
3. Install **Dotty StackChan**.
4. Configure at least `host_ip` (your HAOS LAN IP reachable by the StackChan ESP32-S3 over WiFi) and `llm_url` (e.g., Sweetheart Core at `http://<HAOS_LAN_IP>:11434/v1`).
5. Start the App and open **Dotty** in the Home Assistant sidebar (Ingress).

## First-Boot Model Provisioning

- On first boot, the dashboard (`:8081` via Ingress) and behaviour daemon (`:8090`) start immediately.
- `xiaozhi-server` automatically downloads missing weights for your selected ASR (`SenseVoiceSmall` or `whisper-small.en-ct2`) and `LocalPiper` voice into `/data/dotty/models/` before opening ports `8000`/`8003`. Watch the App logs during the initial ~1–3 minute download.
- To supply custom or pre-downloaded weights without downloading, place them under `/share/dotty/models/<SenseVoiceSmall|piper|whisper-small.en-ct2>/`. Each subdirectory overrides independently without touching baked-in `SileroVAD`.

## Pointing StackChan at HAOS

Set your StackChan firmware OTA URL to:
```
http://<HAOS_LAN_IP>:8003/xiaozhi/ota/
```
The OTA response advertises `ws://<HAOS_LAN_IP>:8000/xiaozhi/v1/` and `http://<HAOS_LAN_IP>:8090/api/vision/explain`.

## Configuration Overrides

- **Custom Xiaozhi YAML:** Place `/share/dotty/.config.yaml` to override the generated Xiaozhi configuration. The App logs a warning on startup and validates YAML safely before applying it.
- **Extra environment variables:** Place `/data/dotty/.env.extra` inside App data to append custom environment variables.
- **Live git sync (`repo_url`):** Optionally set `repo_url` to fetch the latest code into `/app` on startup. Boot fails open to pre-baked code if offline or unreachable.

## Security & Network Notes

- **Dashboard (`8081/tcp`):** Disabled on the LAN by default (`null`) so access is authenticated exclusively through Home Assistant Ingress.
- **Trusted LAN ports (`8000`, `8003`, `8090`):** These ports serve StackChan hardware on your local WiFi network and **must not be exposed to the public internet**. `/xiaozhi/admin/*` on `:8003` is automatically protected by a persisted `DOTTY_ADMIN_TOKEN` shared across all three internal services.
- **Perception relay note:** `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` controls whether firmware perception events (`face_detected`, `sound_event`, etc.) are relayed to `dotty-behaviour`. Check `face.todo` / `textMessageHandlerRegistry.py` if you want to toggle that relay.
