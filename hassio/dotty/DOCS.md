# Dotty StackChan Home Assistant App

Home Assistant OS-native voice server (`xiaozhi-esp32-server`) and MQTT Discovery behaviour daemon (`dotty-behaviour`) packaged as a single slim Home Assistant App for M5Stack StackChan hardware.

## Prerequisites & Hardware Requirements

- **Home Assistant Add-ons:**
  - **Whisper** (`core_whisper`, Wyoming ASR on `core-whisper:10300`) — handles speech-to-text over the internal HAOS network.
  - **Piper** (`core_piper`, Wyoming TTS on `core-piper:10200`) — handles text-to-speech over the internal HAOS network.
  - **Mosquitto broker** (`core_mosquitto`) — automatically discovered via HA Supervisor `services: ["mqtt:want"]` to expose **Dotty StackChan** as a native Home Assistant device (14 entities).
- **RAM:** ~180–230 MB RSS total for both services (`xiaozhi-server` + `dotty-behaviour`) on a single `python:3.12-slim` runtime.
- **Architecture:** `amd64` and `aarch64` (arm64).

## Installation

1. Ensure the official Home Assistant **Whisper** (`core_whisper`), **Piper** (`core_piper`), and **Mosquitto** (`core_mosquitto`) add-ons are installed and running.
2. *(Optional — custom voice)* To use Dotty's custom `en_US-bobby-medium` Piper voice with `core_piper`, stage the voice files into HAOS `/share/piper/` and restart `core_piper`:
   ```bash
   python3 scripts/stage-haos-piper-voice.py --dest /share/piper
   ```
3. In Home Assistant, go to **Settings → Apps → App Store → Repositories** (three-dots menu) and add:
   ```
   https://github.com/jcdietrich/dotty-stackchan
   ```
4. Install **Dotty StackChan**.
5. Configure `host_ip` (your HAOS LAN IP reachable by StackChan WiFi), `llm_model`, and `llm_api_key` (`llm_url` defaults to `http://<host_ip>:11434/v1` when blank; Wyoming & Mosquitto defaults work automatically).
6. Start the App. **Dotty StackChan** automatically appears under **Settings → Devices & services → MQTT**.

## Native Home Assistant Entities

- **Controls:** `select.dotty_state` (`idle`, `talk`, `story_time`, `security`, `sleep`, `dance`), `switch.dotty_kid_mode`, `switch.dotty_smart_mode`, `text.dotty_say`, `select.dotty_avatar_skin`, `number.dotty_volume`, `button.dotty_take_photo`, `button.dotty_abort`
- **Telemetry:** `binary_sensor.dotty_connected`, `binary_sensor.dotty_listening`, `binary_sensor.dotty_face_detected`, `binary_sensor.dotty_head_petted`, `sensor.dotty_last_event`, `sensor.dotty_last_response` (`device_class: timestamp`, with the full spoken reply in the `text` attribute plus `request_text`, `source`, and `latency_ms`)

### Example Lovelace Card

```yaml
type: entities
title: Dotty StackChan
entities:
  - entity: binary_sensor.dotty_connected
  - entity: binary_sensor.dotty_listening
  - entity: select.dotty_state
  - entity: switch.dotty_kid_mode
  - entity: switch.dotty_smart_mode
  - entity: select.dotty_avatar_skin
  - entity: number.dotty_volume
  - entity: text.dotty_say
  - entity: button.dotty_take_photo
  - entity: button.dotty_abort
  - entity: sensor.dotty_last_response
    secondary_info: last-changed
  - type: attribute
    entity: sensor.dotty_last_response
    attribute: text
    name: Last Reply
```

### Example Bedtime & Wake Automation

```yaml
alias: Dotty Bedtime Schedule
mode: single
triggers:
  - trigger: time
    at: "20:00:00"
    id: sleep
  - trigger: time
    at: "08:00:00"
    id: wake
actions:
  - action: select.select_option
    target:
      entity_id: select.dotty_state
    data:
      option: "{{ 'sleep' if trigger.id == 'sleep' else 'idle' }}"
```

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

- **Custom Xiaozhi YAML:** Place `/share/dotty/.config.yaml` to override the generated Xiaozhi configuration.
- **Extra environment variables:** Place `/data/dotty/.env.extra` inside App data to append custom environment variables.
- **Live git sync (`repo_url`):** Defaults to empty (`""`) so the App boots deterministically from pre-baked code.

## Security & Network Notes

- **Trusted LAN ports (`8000`, `8003`, `8090`):** Serve StackChan hardware on your local WiFi network and **must not be exposed to the public internet**. `/xiaozhi/admin/*` on `:8003` is protected by a persisted `DOTTY_ADMIN_TOKEN`.
