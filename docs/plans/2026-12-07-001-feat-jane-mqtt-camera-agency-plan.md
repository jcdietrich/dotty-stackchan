---
title: Jane MQTT Camera Agency - Plan
type: feat
date: 2026-12-07
topic: jane-mqtt-camera-agency
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-brainstorm
execution: code
---

# Jane MQTT Camera Agency - Plan

## Goal Capsule

- **Objective:** Build a lightweight standalone Python HA-MQTT camera bridge (`camera-bridge/`, packaged for Docker and as an independent HAOS App under `hassio/jane-camera-bridge/`) giving Jane bi-directional MQTT control and throttled motion/person stills over two Home Assistant Tapo cameras, completely independent of Dotty.
- **Product authority:** This document owns the product contract and implementation plan for Jane's room-camera agency and unrequested still delivery. Dotty's existing `/api/jane/*` surface and Jane's external agent runtime are outside active scope.
- **Product Contract preservation:** Product Contract unchanged (noted that both Tapo cameras are now exposed in Home Assistant).
- **Execution profile:** Python 3.11+ async service with `pytest` unit/mock-integration suite and `ruff` linting, plus standalone HAOS App manifest and Docker packaging.
- **Stop conditions:** Stop and escalate if the live Home Assistant `tapo_control` integration does not expose expected PTZ/preset/privacy/camera-proxy entities or if the target MQTT broker cannot enforce topic ACLs.
- **Open blockers:** None.

---

## Product Contract

### Summary

Give Jane bi-directional MQTT agency over Home Assistant Tapo cameras, completely independent of Dotty. Jane can jump to named presets, nudge pan and tilt freely with automatic post-move still capture, or take a still on demand. She also receives occasional unrequested raw stills from throttled motion/person events, guarded by Tapo privacy mode, a manual kill switch, post-move motion-echo suppression, and scoped MQTT access, with per-camera addressing across both Tapo cameras currently exposed in Home Assistant.

### Problem Frame

Jane currently interacts with the room through Dotty's StackChan hardware and `/api/jane/control` HTTP surface. That ties her visual reach to StackChan's fixed tabletop position and requires Dotty to be online, even though the household now has two Home Assistant-managed Tapo PTZ cameras and may later remove Jane's control over Dotty altogether. Without direct, decoupled camera agency and occasional ambient stills over an extensible event bus, Jane cannot look around the room on her own or maintain passive visual awareness of what is happening at home.

### Key Decisions

- **Bi-directional MQTT as the camera contract** — Chosen over extending `dotty-behaviour`'s HTTP control surface and over calling Home Assistant's native REST/WebSocket API or MCP server directly, so room cameras stay independent of Dotty, avoid exposing broad Home Assistant entity APIs to Jane, and establish a single push-and-command event bus for future home events. Governs R1, R2, R3, R5, R11, R12, R13.
- **Two-phase delivery anchored on core agency** — Phase 1 ships camera positioning, on-demand stills, guardrails, and scoped MQTT access (R1–R4, R6, R8–R9, R11–R17); Phase 2 layers ambient motion/person stills and echo suppression (R5, R7, R10) once real MQTT image latency and Jane's consumption behavior are observed. Governs R1, R2, R3, R4, R5, R7, R10.
- **Raw still images over local VLM text summaries** — Jane has multimodal vision and inspects the actual image directly, paired with lightweight metadata. Governs R4, R5, R6.
- **Auto-capture after every positioning move** — Moving to a preset or nudging waits for the motor to settle and publishes a fresh still so Jane immediately sees where she aimed and can adjust. Governs R4, R10.
- **Privacy mode and manual kill switch are the sole suppression guardrails** — Tapo privacy mode and an explicit user toggle gate captures and moves; Dotty-coupled modes (`sleep`, `kid_mode`) and quiet-hours schedules are excluded so cameras stay decoupled. Governs R8, R9, R12.
- **Per-camera addressing from day one** — Topics, metadata, and retained state identify the target camera so multiple Tapo cameras operate cleanly without contract redesign. Governs R6, R11, R12.

### Actors

- A1. **Jane** — External multimodal AI agent that publishes camera commands over MQTT, subscribes to camera stills and state, maintains silent awareness by default, and decides when to speak aloud.
- A2. **Household owner** — Configures camera presets in Home Assistant/Tapo, controls Tapo privacy mode and the manual kill switch, and experiences Jane's occasional reactions.
- A3. **Home Assistant & Tapo cameras** — Owns the two Tapo camera integrations (`Tapo: Cameras Control`), exposing PTZ controls, presets, snapshot capture, motion/person detection, and privacy-mode state.

### Requirements

**Camera control and agency (Phase 1 — irreducible core)**

- R1. Jane can command a named camera over MQTT to move to any configured preset.
- R2. Jane can command a named camera over MQTT to nudge pan or tilt directionally (up, down, left, or right).
- R3. Jane can command a named camera over MQTT to capture and publish a fresh raw still image on demand.
- R4. After any preset or directional positioning command completes and the camera motor settles, the system captures and publishes a fresh raw still image for that camera so Jane can inspect the resulting view and adjust.

**Unrequested stills and ambient awareness (Phase 2, except R6 in Phase 1)**

- R5. The system publishes occasional unrequested raw still images over MQTT for each enabled camera, triggered by throttled motion/person detection events (no periodic idle timer in initial release; Jane uses R3 on-demand capture to inspect a quiet room).
- R6. Every published still includes structured metadata naming the camera identifier, trigger reason (on-demand, post-move, or motion/person), timestamp, and current preset when known.
- R7. Camera-side trigger metadata distinguishes unrequested motion/person stills from requested ones so Jane's runtime can note unrequested stills silently by default and choose when to speak aloud.

**Guardrails, reliability, and state visibility (Phase 1, except R10 in Phase 2)**

- R8. When Tapo privacy mode is enabled on a camera, the system blocks all still captures and positioning commands for that camera.
- R9. A manual kill switch lets the household owner block all still captures (unrequested and on-demand) and Jane's camera positioning at any time.
- R10. Motion-triggered unrequested stills are suppressed during and briefly after Jane's own positioning commands on that camera so camera movement does not trigger self-motion echo stills.
- R11. The system publishes retained per-camera state over MQTT reflecting privacy mode, kill-switch status, available presets, and current preset so Jane can check availability before acting.
- R13. MQTT connections require per-client authentication and least-privilege topic authorization so Jane can only publish to camera command topics and subscribe to camera still and state topics, cannot modify privacy mode or kill-switch controls, and cannot access unrelated broker topics.
- R14. Raw camera stills are published non-retained (never persisted as retained MQTT messages or stored indefinitely on disk) and transmitted only over a trusted local/VPN network or TLS-encrypted MQTT transport.
- R15. Every inbound camera command receives explicit rejection or error feedback over MQTT when blocked by a guardrail, targeting an offline camera, or referencing an invalid preset so Jane does not hang waiting for a still.
- R16. Positioning and capture commands are serialized per camera so a new move cannot interrupt an in-flight settle-and-capture cycle or expire its motion-echo suppression window prematurely.
- R17. Inbound MQTT commands are validated against an explicit allowlist of enabled camera identifiers, presets, and nudge directions, and are rate-limited to prevent rapid PTZ cycling or on-demand capture flooding.

**Independence and multi-camera readiness (Phase 1)**

- R12. Camera control and unrequested still publishing run with zero runtime dependency on Dotty (`dotty-behaviour` or StackChan) and address cameras by identifier so multiple Tapo cameras operate without changing the contract.

### Key Flows

```mermaid
flowchart TB
  Jane[A1: Jane over MQTT] -->|preset / nudge / capture| Guard{Privacy mode or kill switch active?}
  Motion[A3: Motion or person event] --> Echo{Post-move echo window?}
  Echo -->|yes| Drop[Suppress motion still]
  Echo -->|no| MGuard{Privacy mode or kill switch active?}
  MGuard -->|yes| Drop
  MGuard -->|no| Cam[A3: Tapo Camera via HA]
  Guard -->|yes| Block[Block action & send error feedback]
  Guard -->|no| Cam
  Cam -->|settle if moved + capture| Still[Publish non-retained raw still + metadata over MQTT]
  Still --> Jane
```

- F1. Active positioning with visual feedback
  - **Trigger:** Jane publishes a preset or directional nudge command for a named camera over MQTT.
  - **Actors:** A1, A3
  - **Steps:** The system checks privacy mode and the kill switch; if allowed, it enters a short motion-echo suppression window, executes the PTZ move on the target camera, waits for the motor to settle, captures a raw still, and publishes the image with `post-move` metadata over MQTT.
  - **Outcome:** Jane sees the updated camera view and can nudge again or stop.
  - **Covered by:** R1, R2, R4, R6, R8, R9, R10, R11, R12, R14, R15, R16, R17
- F2. On-demand still capture
  - **Trigger:** Jane publishes a capture command for a named camera over MQTT.
  - **Actors:** A1, A3
  - **Steps:** The system checks privacy mode and the kill switch; if allowed, it captures a raw still from the target camera and publishes the image with `on-demand` metadata over MQTT.
  - **Outcome:** Jane receives a current still without moving the camera.
  - **Covered by:** R3, R6, R8, R9, R12, R14, R15, R16, R17
- F3. Unrequested ambient still delivery
  - **Trigger:** A camera detects motion/person outside cooldown and outside the post-move echo window.
  - **Actors:** A3, A1
  - **Steps:** The system checks privacy mode and the kill switch; if allowed, it captures a raw still and publishes the non-retained image with `motion`/`person` metadata over MQTT. Jane inspects the still and silently updates awareness or speaks up if something interesting changed.
  - **Outcome:** Jane stays passively aware of the room without constant polling or forced commentary.
  - **Covered by:** R5, R6, R7, R8, R9, R10, R12, R14

### Acceptance Examples

- AE1. **Covers R1, R4, R6, R10, R16.**
  - **Given:** Tapo camera (`living_room`) is online with privacy mode off and kill switch off.
  - **When:** Jane sends a move command to preset `desk` (or a `left` directional nudge).
  - **Then:** The camera moves, waits for the motor to settle, publishes one non-retained raw still with `post-move` metadata and camera ID `living_room`, and does not publish a duplicate `motion` still caused by its own motor movement.
- AE2. **Covers R8, R11, R15.**
  - **Given:** Tapo privacy mode is enabled on `living_room`.
  - **When:** Motion occurs or Jane sends a nudge/capture command for `living_room`.
  - **Then:** No still is captured, the camera does not move, Jane receives explicit rejection feedback for her command, and retained MQTT state for `living_room` reports privacy mode active.
- AE3. **Covers R9, R11, R15.**
  - **Given:** The household owner turns on the manual kill switch.
  - **When:** Motion occurs or Jane sends a positioning or on-demand capture command.
  - **Then:** No still is captured, the camera does not move, Jane receives explicit rejection feedback for blocked commands, and retained MQTT state reflects the paused status until the kill switch is turned off.
- AE4. **Covers R5, R6, R7, R14.**
  - **Given:** Privacy mode and kill switch are off, and `living_room` detects a person or motion after the motion cooldown has elapsed.
  - **When:** The motion event fires.
  - **Then:** One non-retained raw still is published over MQTT with camera ID, trigger reason, timestamp, and current preset; repeated motion within the cooldown window does not flood Jane with stills.
- AE5. **Covers R12.**
  - **Given:** `dotty-behaviour` and StackChan are stopped or offline, and both Tapo cameras (`living_room` and `office`) are configured.
  - **When:** Jane commands `office` to capture a still or move to a preset, or `office` detects motion.
  - **Then:** All commands, guardrails, and published stills for `office` succeed independently of Dotty and remain clearly distinguished from `living_room`.

### Scope Boundaries

- **Jane's external agent runtime** — Out of scope; this plan owns the Home Assistant / MQTT camera side and defines the MQTT contract, while Jane's MQTT subscriber/publisher, image ingestion, and silent-vs-spoken reaction policy are implemented separately in Jane's runtime.
- **Migrating Dotty's `/api/jane/*` actions to MQTT** — Deferred; the household may later remove Jane's control of Dotty altogether, so Dotty migration is out of scope.
- **StackChan's built-in camera (`IdlePhotographer` / `take_photo`)** — Untouched; remains separate from Home Assistant room cameras.
- **Local VLM text descriptions of room-camera stills** — Excluded; Jane inspects raw images directly.
- **Dotty `sleep`, `kid_mode`, or quiet-hours gating** — Excluded; only Tapo privacy mode and the manual kill switch gate camera activity.
- **Live video streaming, audio, or continuous recording** — Excluded; still images and PTZ positioning only.

### Dependencies & Assumptions

- **Home Assistant Tapo integration:** Both Tapo cameras are configured in Home Assistant via `Tapo: Cameras Control`, exposing camera snapshot proxy, PTZ/preset, motion/person, and privacy-mode entities.
- **Shared MQTT broker:** Both the camera bridge and Jane's runtime connect to the same authenticated MQTT broker (such as the HAOS Mosquitto broker add-on) over a trusted LAN/VPN or TLS.
- **Jane's runtime capabilities:** Assumed that Jane's external runtime can subscribe to MQTT topics, publish JSON command payloads, and consume base64-encoded JPEG images from the atomic still JSON message.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Standalone async Python HA-MQTT bridge (`camera-bridge/`) packaged independently as an HAOS App (`hassio/jane-camera-bridge/`) and Docker service** — Home Assistant's native `mqtt.publish` cannot read binary JPEG files in Jinja templates; a dedicated async Python bridge fetches JPEG bytes in memory via HA's `/api/camera_proxy` (zero disk writes), owns per-camera serialization and guardrails in testable code, and runs with zero runtime dependency on Dotty. Governs R4, R8, R9, R12, R14, R16.
- KTD2. **Single atomic JSON still message with base64 JPEG on `jane/cameras/<camera_id>/still`** `(session-settled: user-directed — chosen over split binary JPEG + JSON metadata topics: eliminates message-correlation races for Jane's external runtime)` — Every still publishes with `retain=False`, carrying `camera_id`, `trigger`, `timestamp`, `preset`, `request_id` (when command-initiated), `content_type`, and `image_b64` in one atomic MQTT payload. Governs R3, R4, R5, R6, R7, R14.
- KTD3. **Home Assistant WebSocket `state_changed` subscription paired with REST API actuation** — Subscribing to HA's WebSocket API (`ws://supervisor/core/websocket` in HAOS or `ws://<ha_host>:8123/api/websocket` in standalone Docker) delivers real-time motion/person, privacy-mode, preset, and kill-switch changes without polling; REST calls (`POST /api/services/select/select_option`, `POST /api/services/tapo_control/ptz`, `GET /api/camera_proxy/<entity>`) work identically across HAOS Supervisor and standalone Docker. Governs R1, R2, R3, R5, R8, R9, R11, R12.
- KTD4. **Fail-closed guardrails with cached preset lists during privacy mode** — When a camera's privacy switch or the kill-switch entity is `unknown`, `unavailable`, or missing, the bridge treats that guardrail as active (blocking captures and moves). Because `tapo_control` marks `select.<cam>_move_to_preset` unavailable while privacy mode is enabled, the bridge caches the last known `available_presets` list so retained MQTT state stays informative while privacy mode is on. Governs R8, R9, R11, R15.
- KTD5. **Single global HA `input_boolean` kill switch by default with optional per-camera override** — A single `input_boolean` toggle in Home Assistant keeps daily household control simple across two cameras, while allowing an optional per-camera `kill_switch_entity` field in config to override or OR with the global switch later without changing the MQTT contract. Governs R9, R11, R12.
- KTD6. **Dedicated least-privilege MQTT accounts, Mosquitto ACL template, and bridge-side allowlist + rate limiter** — The bridge and Jane authenticate with separate MQTT credentials; a shipped Mosquitto ACL template restricts Jane to publishing on `jane/cameras/+/cmd` and subscribing to `jane/cameras/+/still`, `jane/cameras/+/state`, and `jane/cameras/+/error`. Independently, the bridge validates every inbound command against configured camera IDs, presets, and nudge directions and enforces a configurable per-camera minimum command interval (default `3.0s`). Governs R13, R14, R15, R17.

### High-Level Technical Design

#### Component Topology

```mermaid
flowchart TB
  subgraph HA["Home Assistant Core"]
    Tapo1["Tapo Camera 1 (tapo_control)"]
    Tapo2["Tapo Camera 2 (tapo_control)"]
    Kill["input_boolean kill switch"]
    WS["HA WebSocket API (state_changed)"]
    REST["HA REST API (/api/services, /api/camera_proxy)"]
  end

  subgraph Bridge["camera-bridge (Standalone Python / HAOS App)"]
    Tracker["HAStateTracker (privacy, kill switch, presets cache)"]
    Engine["CameraEngine (per-camera Lock, guardrails, rate limit, echo window)"]
    Ambient["MotionStillConsumer (cooldown + echo gate)"]
    MQTTClient["MqttTransport (auth/TLS, retained state, non-retained stills/errors)"]
  end

  subgraph Broker["Authenticated MQTT Broker (Mosquitto + ACLs)"]
    Cmd["jane/cameras/+/cmd"]
    Still["jane/cameras/+/still (retain=false)"]
    State["jane/cameras/+/state (retain=true)"]
    Err["jane/cameras/+/error (retain=false)"]
  end

  Jane["A1: Jane (External Runtime)"]

  WS --> Tracker
  Tracker --> Engine
  Tracker --> Ambient
  Tracker --> MQTTClient
  Engine --> REST
  Ambient --> REST
  REST --> Tapo1
  REST --> Tapo2
  Kill --> WS
  MQTTClient <--> Cmd
  MQTTClient --> Still
  MQTTClient --> State
  MQTTClient --> Err
  Jane <--> Broker
```

#### Serialized Move-and-Capture Sequence (F1 / AE1)

```mermaid
sequenceDiagram
  participant J as Jane (MQTT)
  participant M as MqttTransport
  participant E as CameraEngine
  participant H as HA REST API
  participant W as HA WebSocket

  J->>M: publish jane/cameras/living_room/cmd {action: preset, preset: desk, request_id}
  M->>E: dispatch(camera_id, cmd)
  E->>E: validate allowlist, rate limit, privacy_mode, kill_switch
  E->>E: acquire per-camera asyncio.Lock
  E->>E: open post-move echo window (now + settle + echo_secs)
  E->>H: POST /api/services/select/select_option (desk)
  E->>E: sleep settle_secs (default 2.5s)
  W-->>E: motion=on (suppressed by active echo window)
  E->>H: GET /api/camera_proxy/camera.living_room_hd (bytes in memory)
  E->>M: publish non-retained jane/cameras/living_room/still (trigger=post-move, image_b64)
  E->>E: extend echo window from completion & release Lock
  M-->>J: deliver atomic still JSON
```

#### MQTT Topic Contract

| Topic | Direction | Retain | Payload Shape (Directional) |
|---|---|---|---|
| `jane/cameras/<camera_id>/cmd` | Jane → Bridge | `false` | `{"action": "preset"\|"nudge"\|"capture", "preset": "...", "direction": "up"\|"down"\|"left"\|"right", "request_id": "..."}` |
| `jane/cameras/<camera_id>/still` | Bridge → Jane | `false` | `{"camera_id": "...", "trigger": "on-demand"\|"post-move"\|"motion"\|"person", "timestamp": "ISO-8601", "preset": "...\|null", "request_id": "...\|null", "content_type": "image/jpeg", "image_b64": "..."}` |
| `jane/cameras/<camera_id>/state` | Bridge → Jane | `true` | `{"camera_id": "...", "online": bool, "privacy_mode": bool, "kill_switch": bool, "busy": bool, "available_presets": [...], "current_preset": "...\|null", "updated_at": "ISO-8601"}` |
| `jane/cameras/<camera_id>/error` | Bridge → Jane | `false` | `{"camera_id": "...", "request_id": "...\|null", "code": "privacy_mode"\|"kill_switch"\|"rate_limited"\|"invalid_command"\|"camera_offline"\|"ha_error", "message": "...", "timestamp": "ISO-8601"}` |

### Output Structure

```text
camera-bridge/
├── Dockerfile
├── README.md
├── config.example.yaml
├── mosquitto.acl.example
├── requirements.txt
└── camera_bridge/
    ├── __init__.py
    ├── config.py
    ├── models.py
    ├── ha_client.py
    ├── state_tracker.py
    ├── engine.py
    ├── ambient.py
    ├── mqtt_transport.py
    └── main.py
hassio/
└── jane-camera-bridge/
    ├── config.yaml
    ├── Dockerfile
    ├── DOCS.md
    ├── CHANGELOG.md
    └── rootfs/
        └── usr/bin/run-camera-bridge.sh
tests/
└── camera_bridge/
    ├── __init__.py
    ├── test_config.py
    ├── test_ha_client.py
    ├── test_engine.py
    ├── test_mqtt_transport.py
    ├── test_ambient.py
    └── test_haos_camera_bridge_manifest.py
```

### Default Timing Parameters (Configurable)

- Motor-settle wait after PTZ move (`settle_seconds`): `2.5`
- Post-move motion-echo suppression window after move finishes (`echo_suppression_seconds`): `15.0`
- Unrequested motion/person still cooldown per camera (`motion_cooldown_seconds`): `120.0`
- Inbound command minimum interval per camera (`command_min_interval_seconds`): `3.0`
- HA REST snapshot/service request timeout (`ha_timeout_seconds`): `10.0`

### Risks & Dependencies

- **Live Tapo entity names:** The two Tapo cameras in Home Assistant may expose `binary_sensor.<cam>_cell_motion_detection` vs. `binary_sensor.<cam>_person_detection` depending on firmware/ONVIF support; `config.yaml` therefore accepts explicit entity IDs per camera (with optional `person_sensor_entity` and `motion_sensor_entity` so either or both work).
- **MQTT broker & ACL provisioning:** No MQTT broker is deployed inside this repo; operators run Mosquitto (e.g., HAOS Mosquitto add-on) and configure separate `camera_bridge` and `jane` credentials using `camera-bridge/mosquitto.acl.example`.
- **Reconnection resilience:** Both HA WebSocket and MQTT connections can drop during HA restarts; both clients must reconnect with exponential backoff and re-sync initial entity states + retained MQTT state upon reconnect.
- **Mirror/packaging discipline:** `hassio/jane-camera-bridge/` must remain completely independent of `hassio/dotty/` and `scripts/sync-haos.sh` so removing or stopping Dotty never affects the camera bridge.

### Sequencing

1. **Phase 1 — Core Camera Agency (irreducible core):** `U1` → `U2` → `U3` → `U4` (delivers full PTZ presets, directional nudges with settle-and-capture, on-demand stills, fail-closed privacy/kill-switch guardrails, allowlisting/rate-limiting, retained state, and explicit error feedback across both cameras).
2. **Phase 2 — Ambient Awareness:** `U5` (layers throttled motion/person unrequested stills and post-move echo suppression on top of the verified Phase 1 bridge).
3. **Packaging & Operations:** `U6` (standalone Docker + independent HAOS App under `hassio/jane-camera-bridge/`, Mosquitto ACL template, and operator docs).

---

## Implementation Units

### U1. Camera bridge configuration, allowlist & MQTT contract types

- **Goal:** Define validated YAML/env configuration (supporting multiple Tapo cameras, HA connection, MQTT auth/TLS, and timing defaults) plus typed models for MQTT commands, stills, retained state, and errors.
- **Requirements:** R1, R2, R3, R6, R12, R13, R14, R17, KTD1, KTD2, KTD5, KTD6
- **Dependencies:** None
- **Files:**
  - Create: `camera-bridge/camera_bridge/__init__.py`
  - Create: `camera-bridge/camera_bridge/config.py`
  - Create: `camera-bridge/camera_bridge/models.py`
  - Create: `camera-bridge/config.example.yaml`
  - Create: `camera-bridge/requirements.txt`
  - Test: `tests/camera_bridge/__init__.py`
  - Test: `tests/camera_bridge/test_config.py`
- **Approach:**
  1. Model per-camera config (`camera_id`, `camera_entity`, `preset_select_entity`, `privacy_switch_entity`, optional `motion_sensor_entity`, optional `person_sensor_entity`, optional `kill_switch_entity`, optional explicit `allowed_presets` override, optional `ptz_enabled` flag for future non-PTZ cameras).
  2. Support both HAOS Supervisor env resolution (`SUPERVISOR_TOKEN` → `http://supervisor/core/api` + `ws://supervisor/core/websocket`) and standalone Docker env (`HA_URL` + `HA_TOKEN`).
  3. Validate MQTT settings: require non-empty `username` and `password` (per R13), support TLS CA/verify options (per R14), and validate positive timing bounds.
  4. Define strict command parser validating `action` (`preset`, `nudge`, `capture`), `direction` (`up`, `down`, `left`, `right`), and non-empty `preset` name (per R17).
- **Patterns to follow:** Pydantic v2 config/model style used in `dotty-behaviour/config.py` and `dotty-behaviour/routes/jane.py`; Ruff lint rules in `pyproject.toml`.
- **Test scenarios:**
  - Valid two-camera YAML config loads cleanly with default timing parameters and Supervisor fallback.
  - Missing MQTT credentials or invalid timing values raise validation errors.
  - Duplicate `camera_id` or malformed `camera_id` (containing MQTT wildcards `+`, `#`, `/`) is rejected.
  - Command parser accepts valid `preset`, `nudge`, and `capture` payloads and rejects unknown actions, invalid directions, or missing required fields.
  - Still and error payload serializers produce valid JSON with `image_b64` and required metadata fields per R6 and KTD2.
- **Verification:** All `tests/camera_bridge/test_config.py` tests pass and `ruff check camera-bridge tests/camera_bridge` is clean.

### U2. Home Assistant WebSocket state tracker & REST camera client

- **Goal:** Implement the async Home Assistant REST client (PTZ nudges, preset selection, in-memory JPEG snapshot fetch) and WebSocket `state_changed` tracker (live privacy mode, kill switch, preset caching, and motion/person event callbacks).
- **Requirements:** R1, R2, R3, R8, R9, R11, R12, KTD3, KTD4
- **Dependencies:** U1
- **Files:**
  - Create: `camera-bridge/camera_bridge/ha_client.py`
  - Create: `camera-bridge/camera_bridge/state_tracker.py`
  - Test: `tests/camera_bridge/test_ha_client.py`
- **Approach:**
  1. `HAClient` wraps `httpx.AsyncClient` with Bearer auth (`SUPERVISOR_TOKEN` or `HA_TOKEN`): `move_to_preset` calls `POST /api/services/select/select_option`, `nudge` calls `POST /api/services/tapo_control/ptz` (`pan: LEFT|RIGHT` or `tilt: UP|DOWN`), `fetch_snapshot` calls `GET /api/camera_proxy/<camera_entity>` returning raw bytes in memory without touching disk, and `get_states` fetches initial entity snapshot on boot/reconnect.
  2. `HAStateTracker` connects to HA WebSocket (`auth_required` → `auth` → `subscribe_events` for `state_changed`), tracks per-camera `privacy_mode`, `online`, `current_preset`, cached `available_presets` (per KTD4), and global/per-camera `kill_switch`.
  3. Apply fail-closed guardrail semantics (per KTD4): `unknown` or `unavailable` on privacy switch or kill switch evaluates as blocked.
  4. Emit async callbacks on state changes (for retained MQTT state republishing) and on motion/person `off → on` transitions (for U5). Reconnect with bounded exponential backoff and full state resync on drop.
- **Patterns to follow:** Async HTTP client patterns in `dotty-behaviour/dispatch/xiaozhi.py` with clean dependency injection for fake clocks/transports in tests.
- **Test scenarios:**
  - REST client sends exact `select/select_option`, `tapo_control/ptz`, and `/api/camera_proxy/<entity>` requests with Bearer token and returns raw JPEG bytes in memory.
  - Non-200 or timeout responses from HA REST raise typed `HAClientError` without leaking tokens.
  - State tracker populates initial state from `get_states` and updates live from WebSocket `state_changed` frames.
  - Covers KTD4: when `select.<cam>_move_to_preset` transitions to `unavailable` during privacy mode, `available_presets` retains the cached list while `privacy_mode` flips `True`.
  - Fail-closed check: `unknown` or `unavailable` privacy-switch or kill-switch entity evaluates as blocked.
  - Motion/person callback fires only on `off → on` edge transitions, not on attribute-only updates or repeated `on` states.
- **Verification:** All `tests/camera_bridge/test_ha_client.py` tests pass with mocked HTTP/WebSocket transports.

### U3. Per-camera command engine, guardrails & settle-and-capture loop (Phase 1 Core)

- **Goal:** Implement the per-camera command orchestrator that enforces allowlists, rate limiting, fail-closed privacy/kill-switch checks, per-camera serialization, motor-settle wait, post-move echo-window tracking, and atomic still capture.
- **Requirements:** R1, R2, R3, R4, R6, R8, R9, R10, R11, R15, R16, R17, KTD2, KTD4, KTD6
- **Dependencies:** U1, U2
- **Files:**
  - Create: `camera-bridge/camera_bridge/engine.py`
  - Test: `tests/camera_bridge/test_engine.py`
- **Approach:**
  1. Maintain one `asyncio.Lock`, one rate-limiter timestamp, and one `echo_suppress_until` monotonic deadline per configured `camera_id`.
  2. Before acquiring the lock, validate `camera_id` against configured allowlist, parse command payload, check preset against cached/configured `available_presets` (for `preset` action), and check per-camera rate limit; emit typed rejection errors immediately on failure (per R15, R17).
  3. Inside the per-camera lock, re-check fail-closed privacy mode, kill switch, and camera online state (closing toggle-race windows); mark camera `busy=True` and trigger retained state publish.
  4. For `preset` or `nudge`: open the echo-suppression window *before* calling HA PTZ, execute the move, sleep `settle_seconds`, re-check guardrails (in case privacy/kill switch flipped mid-settle), fetch snapshot in memory, extend `echo_suppress_until = now + echo_suppression_seconds`, and publish the still with `trigger="post-move"`.
  5. For `capture`: fetch snapshot in memory and publish with `trigger="on-demand"`. Always clear `busy=False` in `finally` and emit `ha_error` feedback if HA fails.
- **Execution note:** Implement guardrail, serialization, and echo-window logic with an injectable monotonic clock and async sleep hook so tests run deterministically in milliseconds.
- **Patterns to follow:** Per-device state and lock isolation patterns in `dotty-behaviour/perception/state.py`.
- **Test scenarios:**
  - Covers F1 / AE1: `preset` and `nudge` commands move the camera, wait `settle_seconds`, capture one still with `trigger="post-move"` and `request_id`, and set the post-move echo-suppression window.
  - Covers F2: `capture` command fetches and publishes one still with `trigger="on-demand"` without calling PTZ or opening an echo window.
  - Covers AE2: command while `privacy_mode=True` (or `unknown`) does not call HA PTZ/snapshot and returns `code="privacy_mode"` error feedback.
  - Covers AE3: command while `kill_switch=True` (or `unknown`) blocks both moves and on-demand captures and returns `code="kill_switch"` error feedback.
  - Guardrail race during settle: if privacy mode or kill switch turns on while waiting for motor settle, capture is aborted and rejection feedback is emitted.
  - Unknown `camera_id`, unknown preset, or invalid direction returns `code="invalid_command"` without touching HA.
  - Rapid commands inside `command_min_interval_seconds` return `code="rate_limited"`.
  - Per-camera serialization (R16): two concurrent commands to the same camera run sequentially without interleaving settle/capture, while commands to two different cameras (`living_room` and `office`) run concurrently.
  - HA timeout/error during move or snapshot returns `code="ha_error"` and resets `busy=False`.
- **Verification:** All `tests/camera_bridge/test_engine.py` tests pass deterministically without real sleeps.

### U4. MQTT transport, retained state publisher & error feedback (Phase 1 Core)

- **Goal:** Wire authenticated/TLS MQTT pub/sub (`aiomqtt` / `paho-mqtt`) to subscribe to `jane/cameras/+/cmd`, dispatch to `CameraEngine`, publish non-retained stills and errors, publish retained per-camera state, and bootstrap the runnable entrypoint.
- **Requirements:** R1, R2, R3, R4, R6, R11, R12, R13, R14, R15, KTD2, KTD6
- **Dependencies:** U1, U2, U3
- **Files:**
  - Create: `camera-bridge/camera_bridge/mqtt_transport.py`
  - Create: `camera-bridge/camera_bridge/main.py`
  - Test: `tests/camera_bridge/test_mqtt_transport.py`
- **Approach:**
  1. Connect to MQTT with username/password authentication and optional TLS context; configure an MQTT Last Will or graceful shutdown hook marking cameras `online=False` if desired while keeping `still` and `error` strictly `retain=False` (per R14).
  2. Subscribe to `jane/cameras/+/cmd` on connect/reconnect; parse `<camera_id>` from topic, reject malformed JSON with `code="invalid_command"` on `jane/cameras/<camera_id>/error`, and route valid commands to `CameraEngine` as bounded background tasks so one camera's settle wait never blocks another camera's messages.
  3. On initial connect, reconnect, and every `HAStateTracker` / `busy` state change, publish retained JSON state to `jane/cameras/<camera_id>/state` (`retain=True`).
  4. Wire `main.py` to load config, run `HAStateTracker` and `MqttTransport` concurrently under `asyncio` with clean SIGTERM/SIGINT shutdown.
- **Patterns to follow:** Clean async lifecycle management and structured logging used in `dotty-behaviour/main.py`.
- **Test scenarios:**
  - Outbound `publish_still` and `publish_error` always pass `retain=False` (enforcing R14).
  - Outbound `publish_state` always passes `retain=True` with all required R11 fields (`online`, `privacy_mode`, `kill_switch`, `busy`, `available_presets`, `current_preset`, `updated_at`).
  - Inbound malformed JSON on `jane/cameras/living_room/cmd` publishes `code="invalid_command"` on `jane/cameras/living_room/error` without crashing the subscriber loop.
  - Covers AE5: commands and state updates for `living_room` and `office` stay strictly isolated on their respective topics with zero Dotty imports or dependencies.
  - Broker disconnect triggers reconnect, resubscribes to `jane/cameras/+/cmd`, and republishes retained state for all configured cameras.
- **Verification:** All `tests/camera_bridge/test_mqtt_transport.py` tests pass; `python -m camera_bridge.main --help` or config dry-run exits cleanly.

### U5. Motion/person ambient still publisher & post-move echo suppression (Phase 2 Ambient)

- **Goal:** Subscribe to `HAStateTracker` motion/person edges and publish throttled, non-retained unrequested stills over MQTT while honoring privacy mode, kill switch, per-camera cooldown, and post-move echo suppression.
- **Requirements:** R5, R6, R7, R8, R9, R10, R12, R14, KTD2, KTD4
- **Dependencies:** U2, U3, U4
- **Files:**
  - Create: `camera-bridge/camera_bridge/ambient.py`
  - Modify: `camera-bridge/camera_bridge/config.py` (add `ambient_enabled: bool = True`)
  - Modify: `camera-bridge/config.example.yaml` (document `ambient_enabled`)
  - Modify: `camera-bridge/camera_bridge/main.py`
  - Test: `tests/camera_bridge/test_ambient.py`
- **Approach:**
  1. Handle `on_motion_event(camera_id, trigger_kind)` where `trigger_kind` is `"person"` or `"motion"`.
  2. Drop silently if privacy mode is active/unknown, kill switch is active/unknown, camera is offline, `now < engine.echo_suppress_until(camera_id)` (per R10), or `now < last_ambient_still_at[camera_id] + motion_cooldown_seconds` (per R5).
  3. Acquire the camera's lock (non-blocking or short check — if a PTZ command is actively running, drop the motion event rather than queueing a stale capture), re-verify guardrails and echo window, fetch snapshot in memory, update `last_ambient_still_at[camera_id]`, and publish non-retained still JSON with `trigger=trigger_kind` and `request_id=None`.
  4. Wire `MotionStillConsumer` into `main.py` behind a config flag (`ambient_enabled: true` by default, allowing Phase 1-only validation before enabling Phase 2).
- **Patterns to follow:** Consumer gating and cooldown patterns in `dotty-behaviour/consumers/idle_photographer.py` without importing or depending on `dotty-behaviour`.
- **Test scenarios:**
  - Covers F3 / AE4: person or motion edge with guardrails off publishes one non-retained still with `trigger="person"` or `trigger="motion"`, `request_id=None`, timestamp, and current preset; subsequent motion inside `motion_cooldown_seconds` is dropped.
  - Covers AE1 / R10: motion edge arriving during an active PTZ move or within `echo_suppression_seconds` after move completion is suppressed.
  - Covers AE2 / AE3: motion edge while privacy mode or kill switch is on (or `unknown`) is silently dropped with no HA snapshot call.
  - Multi-camera isolation (AE5): cooldown and echo suppression on `living_room` do not suppress a legitimate motion still on `office`.
  - Person vs. motion deduplication: when a camera fires both `motion` and `person` simultaneously, cooldown prevents double-publishing for the same event.
- **Verification:** All `tests/camera_bridge/test_ambient.py` tests pass.

### U6. Standalone Docker & HAOS App packaging, Mosquitto ACL template & operator docs

- **Goal:** Package `camera-bridge/` for standalone Docker and as an independent Home Assistant App (`hassio/jane-camera-bridge/`) in this repository, with a ready-to-use Mosquitto ACL template and setup guide for two Tapo cameras.
- **Requirements:** R12, R13, R14, KTD1, KTD6
- **Dependencies:** U4, U5
- **Files:**
  - Create: `camera-bridge/Dockerfile`
  - Create: `camera-bridge/mosquitto.acl.example`
  - Create: `camera-bridge/README.md`
  - Create: `hassio/jane-camera-bridge/config.yaml`
  - Create: `hassio/jane-camera-bridge/Dockerfile`
  - Create: `hassio/jane-camera-bridge/DOCS.md`
  - Create: `hassio/jane-camera-bridge/CHANGELOG.md`
  - Create: `hassio/jane-camera-bridge/rootfs/usr/bin/run-camera-bridge.sh`
  - Modify: `pyproject.toml` (add `camera-bridge/camera_bridge` to coverage source if appropriate)
  - Test: `tests/camera_bridge/test_haos_camera_bridge_manifest.py`
- **Approach:**
  1. Author `hassio/jane-camera-bridge/config.yaml` with `homeassistant_api: true`, `services: ["mqtt:want"]`, `arch: [aarch64, amd64]`, and typed schema for cameras list, kill-switch entity, MQTT overrides, and timing knobs — completely independent of `hassio/dotty/`.
  2. Author `run-camera-bridge.sh` to translate `/data/options.json` (plus optional Supervisor `/services/mqtt` discovery when MQTT host is blank) into runtime config and exec `python -m camera_bridge.main`.
  3. Provide `camera-bridge/mosquitto.acl.example` demonstrating separate `camera_bridge` (read/write `jane/cameras/#`) and `jane` (write `jane/cameras/+/cmd`, read `jane/cameras/+/still`, `jane/cameras/+/state`, `jane/cameras/+/error`) ACL rules.
  4. Document end-to-end setup in `camera-bridge/README.md` and `hassio/jane-camera-bridge/DOCS.md` (creating the HA `input_boolean` kill switch, configuring both Tapo cameras, setting Mosquitto ACLs, and verifying via `mosquitto_pub`/`mosquitto_sub`).
- **Execution note:** This unit is packaging and configuration; verify manifest schema and option translation with unit tests plus a Docker build / live HAOS smoke check.
- **Patterns to follow:** HAOS App manifest structure and test assertions in `hassio/dotty/config.yaml` and `tests/test_haos_manifests.py`.
- **Test scenarios:**
  - HAOS manifest test validates `hassio/jane-camera-bridge/config.yaml` has required fields (`name`, `version`, `slug`, `arch`, `homeassistant_api: true`, `services` including `mqtt:want`), unique slug distinct from `dotty`, and valid schema defaults.
  - Option translation test verifies `/data/options.json` with two cameras produces a valid `camera_bridge` config accepted by U1's validator.
  - Independence check verifies `camera-bridge/` has zero imports from `dotty-behaviour`, `bridge`, or `custom-providers`.
- **Verification:** `tests/camera_bridge/test_haos_camera_bridge_manifest.py` passes and `docker build camera-bridge` succeeds cleanly.

---

## Verification Contract

| Check | Command / Action | Proves |
|---|---|---|
| Unit & mock-integration suite | `pytest tests/camera_bridge/` | U1–U6 logic, AE1–AE5, fail-closed guardrails, per-camera serialization, echo suppression, HAOS manifest |
| Existing repo regression check | `pytest tests/test_haos_manifests.py tests/test_sync_haos.py` | Existing Dotty HAOS App and repo parity unaffected |
| Lint check | `ruff check camera-bridge tests/camera_bridge` | Code quality and import hygiene |
| Standalone container build | `docker build -t jane-camera-bridge camera-bridge/` | Container builds cleanly with zero Dotty dependencies |
| Live smoke test (post-deploy on HAOS) | Publish `capture` and `preset` commands via `mosquitto_pub` as `jane` user on both cameras; toggle privacy mode and kill switch; verify retained state, non-retained stills, error feedback, and ACL denial on non-command topics | End-to-end real Tapo CS200 + Mosquitto ACLs + HA Supervisor API |

---

## Definition of Done

- **Per-unit:** Each unit U1–U6 has its files created/modified, all enumerated test scenarios implemented and passing, and zero lint errors.
- **Global:**
  - Full `pytest tests/camera_bridge/` suite and existing HAOS manifest tests pass.
  - `camera-bridge/` and `hassio/jane-camera-bridge/` have zero runtime or import dependency on Dotty (`dotty-behaviour`, `bridge.py`, `xiaozhi-esp32-server`, or `dotty-pi`).
  - Both Tapo cameras can be configured and addressed independently by `camera_id`, with non-retained atomic JSON+base64 stills, retained per-camera state, fail-closed privacy/kill-switch guardrails, per-camera serialization, and explicit command error feedback.
  - Mosquitto ACL example and operator docs accurately reflect the implemented topic contract.
  - Cleanup: Any dead-end prototypes, temporary debug scripts, or abandoned-attempt code are removed from the diff before completion.
