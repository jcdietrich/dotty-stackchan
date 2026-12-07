# Jane MQTT Camera Bridge

Standalone Home Assistant App giving Jane bi-directional MQTT control and throttled motion/person stills over Tapo cameras, completely independent of Dotty.

## Prerequisites

1. **Tapo: Cameras Control** (HACS) configured in Home Assistant for each Tapo camera (e.g., CS200), with presets saved in the Tapo app.
2. **Manual Kill Switch** in Home Assistant: create an `input_boolean` helper (e.g., `input_boolean.jane_camera_pause`) via **Settings → Devices & Services → Helpers → Toggle**.
3. **Authenticated MQTT Broker** (e.g., Mosquitto broker add-on) with two dedicated users:
   - `camera_bridge` (used by this App)
   - `jane` (used by Jane's external runtime, restricted to `jane/cameras/+/cmd`, `still`, `state`, `error` — see `mosquitto.acl.example`)

> **Important:** Do **not** rely on the shared HAOS `addons` MQTT account — configure a dedicated `camera_bridge` username and password in the App options so Mosquitto ACLs stay least-privilege.

## Configuration

Add each camera under `cameras:` in the App configuration UI with its exact Home Assistant entity IDs (`camera.*`, `select.*_move_to_preset`, `switch.*_privacy`, optional `binary_sensor.*` motion/person sensors, and optional `button.*_move_{up,down,left,right}` PTZ nudge buttons).

## MQTT Topic Contract

- **Commands (Jane → Bridge, non-retained):** `jane/cameras/<camera_id>/cmd`
  - `{"action": "preset", "preset": "desk", "request_id": "req-1"}`
  - `{"action": "nudge", "direction": "left", "request_id": "req-2"}`
  - `{"action": "capture", "request_id": "req-3"}`
- **Stills (Bridge → Jane, non-retained):** `jane/cameras/<camera_id>/still`
  - Atomic JSON with `camera_id`, `trigger` (`on-demand` | `post-move` | `motion` | `person`), `timestamp`, `preset`, `request_id`, `content_type`, and `image_b64`.
- **State (Bridge → Jane, retained):** `jane/cameras/<camera_id>/state`
  - JSON with `online`, `privacy_mode`, `kill_switch`, `busy`, `available_presets`, `current_preset`, `updated_at`.
- **Errors (Bridge → Jane, non-retained):** `jane/cameras/<camera_id>/error`
  - JSON with `camera_id`, `request_id`, `code` (`privacy_mode`, `kill_switch`, `rate_limited`, `invalid_command`, `camera_offline`, `ha_error`), `message`, `timestamp`.

## Smoke Test

```bash
# Watch retained state and incoming stills as Jane
mosquitto_sub -h <broker> -u jane -P <jane_pass> -t 'jane/cameras/#' -v

# Request an on-demand still
mosquitto_pub -h <broker> -u jane -P <jane_pass> \
  -t 'jane/cameras/living_room/cmd' \
  -m '{"action":"capture","request_id":"smoke-1"}'
```
