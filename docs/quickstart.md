---
title: Quickstart
description: From zero to first voice turn on Home Assistant OS.
---

# Quickstart

Get Dotty talking on Home Assistant OS. This is the opinionated happy
path — see [SETUP.md](SETUP.md) for firmware build-from-source details
and [`hassio/dotty/DOCS.md`](../hassio/dotty/DOCS.md) for full HAOS App options.

## What you need

| Item | Notes |
|------|-------|
| **M5Stack CoreS3 + StackChan servo kit** | The robot. See [hardware.md](hardware.md) for details. |
| **Home Assistant OS** | Running the official **Whisper** (`core_whisper`) and **Piper** (`core_piper`) add-ons. No GPU required; Dotty itself uses ~200–350 MB RAM. |
| **2.4 GHz WiFi** | The ESP32-S3 does not support 5 GHz. |

## 1. Flash the firmware

Build the firmware from source and flash it over USB-C. The steps are in
[SETUP.md](../SETUP.md#2-build-and-flash-open-firmware). They use this repo's
pinned `BrettKinny/StackChan@dotty` submodule, and set `CONFIG_OTA_URL` to
`http://<HAOS_LAN_IP>:8003/xiaozhi/ota/` for your Home Assistant host.

> There is no ready-made binary for another server: the firmware's server
> address is compiled in, and the StackChan's on-device Settings app has no
> OTA/server editor. Earlier `fw-v*` GitHub releases carried binaries locked
> to the maintainer's LAN server; those binaries have been removed and the
> releases are now source-only, so build your own. Don't build the
> official `m5stack/StackChan` upstream either: it doesn't include Dotty's
> firmware changes.

Flash the bootloader (`0x0`) and the partition table (`0x8000`) with the app.
If you skip them, the device keeps the partition layout the previous
firmware left behind, and the robot boot-loops on `No bootable app
partitions`. `idf.py flash` writes all of them.

## 2. Install Home Assistant Wyoming add-ons

Ensure both official Home Assistant add-ons are installed and running:

- **Whisper** (`core_whisper`) — exposes Wyoming ASR on `core-whisper:10300`.
- **Piper** (`core_piper`) — exposes Wyoming TTS on `core-piper:10200`.

*(Optional — custom Dotty voice)* To use Dotty's custom `en_US-bobby-medium`
voice in `core_piper`, stage the voice files into HAOS `/share/piper/` and
restart `core_piper`:

```bash
python3 scripts/stage-haos-piper-voice.py --dest /share/piper
```

## 3. Install the Dotty StackChan HAOS App

1. In Home Assistant, go to **Settings → Apps → App Store → Repositories**
   (three-dots menu) and add:
   ```
   https://github.com/jcdietrich/dotty-stackchan
   ```
2. Install **Dotty StackChan**.
3. Configure `host_ip` (your HAOS LAN IP), `llm_url`, `llm_model`, and
   `llm_api_key` (and `wyoming_tts_voice` if not using `en_US-bobby-medium`).
4. Start the App. **Dotty StackChan** automatically appears under
   **Settings → Devices & services → MQTT** with 14 native HA entities.

## 4. Connect the robot

1. Confirm the firmware was built with
   `CONFIG_OTA_URL="http://<HAOS_LAN_IP>:8003/xiaozhi/ota/"` as described in
   [SETUP.md](../SETUP.md#2-build-and-flash-open-firmware).
2. Power on the robot (USB-C or battery).
3. On a fresh flash, **“Welcome! Let's get started.” is expected**. Tap
   **Skip** to bypass the M5Stack account wizard. If the launcher remains,
   open **SETUP** and use its home control to exit into Xiaozhi.
4. Join the temporary `Xiaozhi-*` hotspot, open the browser URL shown on the
   robot (normally `http://192.168.4.1`), and select your 2.4 GHz Wi-Fi.
   The portal's **Advanced** tab can confirm or override `ota_url`.
5. Watch the Dotty StackChan App logs in Home Assistant. The robot should POST
   to the configured OTA URL, receive the WebSocket endpoint, connect, and show
   a face.

The StackChan's on-device Settings app does **not** contain an Advanced
Options or OTA URL field. Wi-Fi credentials are provisioned into NVS through
the browser hotspot portal; `CONFIG_WIFI_SSID` and `CONFIG_WIFI_PASSWORD` are
not firmware options in the pinned source.

## 5. First voice turn

Tap the screen to enter voice mode and say "Hello Dotty!"

You should see:

| LED colour | State |
|------------|-------|
| Green | Listening — you are speaking |
| Orange | Thinking — waiting for LLM response |
| Blue | Talking — playing the response |

The face expression changes to match the response emoji.

## Next steps

- [Change the persona](cookbook/change-persona.md) — give Dotty a different personality.
- [Disable Kid Mode](cookbook/disable-kid-mode.md) — for unrestricted use.
- [Architecture overview](architecture.md) — full data flow.
- [Voice pipeline](voice-pipeline.md) — SileroOnnx VAD + Wyoming Whisper/Piper details.
- [Kid Mode](kid-mode.md) — on by default, what it enforces.
- [Troubleshooting](troubleshooting.md) — common issues and fixes.

---

## Endpoints

| What | URL | Who calls it |
|---|---|---|
| OTA (compile into firmware or set in hotspot portal) | `http://<HAOS_LAN_IP>:8003/xiaozhi/ota/` | The robot on boot |
| WebSocket | `ws://<HAOS_LAN_IP>:8000/xiaozhi/v1/` | The robot after OTA handshake |
| Perception / ambient events | `http://<HAOS_LAN_IP>:8090` | xiaozhi-server → dotty-behaviour |
| Controls & telemetry | Home Assistant → **Devices & services → MQTT → Dotty StackChan** | Humans & HA automations |

## Common operations

- **Logs:** Home Assistant → **Settings → Apps → Dotty StackChan → Log**
- **Restart:** Home Assistant → **Settings → Apps → Dotty StackChan → Restart**
- **Changing voice:** Set `wyoming_tts_voice` in the App configuration and restart.
- **Changing LLM:** Set `llm_url`, `llm_model`, and `llm_api_key` in the App configuration and restart.
- **Overriding Xiaozhi YAML:** Place `/share/dotty/.config.yaml` on HAOS and restart.
