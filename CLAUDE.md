# Dotty

## AI transparency (binding on agents)

This is a human-focused project, made by humans, for humans, that is **openly
AI-assisted**. If you are an AI agent working here, the project's AI policy
([`AI_TRANSPARENCY.md`](./AI_TRANSPARENCY.md)) is binding on you, not just
descriptive. The core rule: **anything you author is acknowledged as such.** In
practice:

- **Keep the `Co-Authored-By:` trailer** naming your model on every commit you
  help write (the global commit/PR conventions already require this — honour
  them, never strip them).
- **Note AI assistance** in PR bodies you draft, and mark substantial AI-drafted
  docs as such.
- **Never present agent work as unaided human work**, and never remove existing
  attribution. Leave the human-accountability chain intact: you propose, a human
  reviews and is accountable for what lands. Don't merge to `main` unattended.

## What This Is

Your Home Assistant OS-native StackChan robot assistant. A self-hosted voice and behaviour stack for the M5Stack **StackChan** desktop robot, packaged as a single slim Home Assistant App (`hassio/dotty/`). Voice I/O routes through `xiaozhi-esp32-server` using ONNX Runtime SileroVAD (`SileroOnnx`), offloading speech-to-text to Home Assistant's **Whisper** add-on (`core-whisper:10300`) and text-to-speech to Home Assistant's **Piper** add-on (`core-piper:10200`) over the Wyoming protocol.

## Architecture

The voice path runs through `OpenAICompat` (pointing at Sweetheart Core or any OpenAI-compatible LLM endpoint), selected via `selected_module.LLM` in the generated Xiaozhi config.

```
                 StackChan hardware → configured persona
                   │  ESP32-S3, xiaozhi firmware (pinned BrettKinny/StackChan@dotty fork)
                   │  WiFi / WebSocket (Xiaozhi protocol)
                   ▼
                 Dotty StackChan HAOS App (single python:3.12-slim container under s6-overlay)
                   ├─ xiaozhi-esp32-server (:8000 WS, :8003 OTA/Admin)
                   │    ├─ VAD: SileroOnnx (baked-in silero_vad.onnx via onnxruntime)
                   │    ├─ ASR: Wyoming → core-whisper:10300 (HA Whisper add-on)
                   │    ├─ TTS: Wyoming → core-piper:10200 (HA Piper add-on, e.g. en_US-bobby-medium)
                   │    └─ LLM: OpenAICompat → Sweetheart Core / Ollama / OpenAI-compatible API
                   ├─ dotty-behaviour (:8090 — perception, vision, ambient consumers, greeter)
                   └─ bridge.py (:8081 — admin dashboard served via Home Assistant Ingress at /ui)
```

All three Dotty services run inside one Home Assistant App container on HAOS; ASR and TTS run in Home Assistant's native `core_whisper` and `core_piper` add-ons.

See `README.md` and `hassio/dotty/DOCS.md` for installation and visual architecture diagrams.

## Network

- **Admin workstation** (this machine): Development/admin workstation. Runs local tests, `ruff`, `scripts/sync-haos.sh`, and firmware builds/flashing.
- **Home Assistant OS host**: runs the Dotty StackChan App alongside `core_whisper` (`core-whisper:10300`) and `core_piper` (`core-piper:10200`).
- **StackChan**: On LAN WiFi only. Needs the HAOS LAN IP for OTA (`http://<HAOS_LAN_IP>:8003/xiaozhi/ota/`) and WebSocket (`ws://<HAOS_LAN_IP>:8000/xiaozhi/v1/`).

## Key Paths

- **Home Assistant App packaging**: `hassio/dotty/` (`config.yaml`, `Dockerfile.base`, `Dockerfile`, `rootfs/`, and synced `app/` mirror)
- **Custom Xiaozhi providers & patches**: `custom-providers/` (`asr/wyoming_asr.py`, `tts/wyoming_tts.py`, `vad/silero_onnx.py`, `openai_compat/openai_compat.py`, `xiaozhi-patches/`)
- **Admin dashboard**: `bridge.py` + `bridge/`
- **Perception & ambient behaviour**: `dotty-behaviour/`
- **Voice staging helper**: `scripts/stage-haos-piper-voice.py` (stages `en_US-bobby-medium` into HAOS `/share/piper/`)

## Ports

| Service | Host | Port | Protocol |
|---------|------|------|----------|
| xiaozhi WebSocket | HAOS LAN IP | 8000 | ws:// |
| xiaozhi OTA/HTTP + Admin | HAOS LAN IP | 8003 | http:// |
| dashboard service (`bridge.py`) | HA Ingress (optional LAN) | 8081 | http:// (`/ui`) |
| dotty-behaviour (perception, vision, greeter) | HAOS LAN IP | 8090 | http:// |

## Config Files to Know

- `hassio/dotty/config.yaml` — HAOS App manifest, options schema (`host_ip`, `llm_*`, `wyoming_asr_*`, `wyoming_tts_*`, etc.), and Ingress config.
- `hassio/dotty/rootfs/usr/bin/options_to_config.py` — translates HAOS `/data/options.json` into Xiaozhi's `.config.yaml` and `/run/dotty/env`.
- `custom-providers/asr/wyoming_asr.py` — Wyoming TCP ASR provider (`core-whisper:10300`).
- `custom-providers/tts/wyoming_tts.py` — Wyoming TCP TTS provider (`core-piper:10200`) with streaming resampling and immediate barge-in abort.
- `custom-providers/vad/silero_onnx.py` — ONNX Runtime SileroVAD v5 provider (no PyTorch).
- `custom-providers/openai_compat/openai_compat.py` — OpenAI-compatible LLM provider.
- `custom-providers/xiaozhi-patches/{http_server,websocket_server,portal_bridge,receiveAudioHandle,textMessageHandlerRegistry,connection,ota_handler}.py` — drop-in overrides against upstream `xiaozhi-esp32-server`.
- `bridge.py` — the **admin dashboard** service (FastAPI, port 8081, served at `/ui` via HA Ingress).
- `dotty-behaviour/` — FastAPI service (port 8090): perception event bus, ambient consumers, vision/audio explain endpoints, proactive greeter, and calendar context.
- `personas/default.md` — default robot persona prompt (swappable).

## Emotion/Expression Protocol

The LLM response MUST start with an emoji. The xiaozhi firmware parses it into a face animation:
😊=smile 😆=laugh 😢=sad 😮=surprise 🤔=thinking 😠=angry 😐=neutral 😍=love 😴=sleepy

Two layers enforce this:
1. **`custom-providers/openai_compat/openai_compat.py` + `custom-providers/textUtils.py`** (`enforce_face_stream`, `FALLBACK_EMOJI`).
2. **xiaozhi-server top-level `prompt:`** generated from `personas/default.md`.

## Key Directories

- `custom-providers/` — custom Wyoming ASR/TTS, SileroOnnx VAD, OpenAICompat LLM, and Xiaozhi patches
- `bridge/` — supporting modules for the `bridge.py` dashboard service (dashboard UI, templates, static assets, CSRF, metrics)
- `dotty-behaviour/` — perception, ambient behaviour, vision explain, and greeter service
- `firmware/` — StackChan firmware submodule (`BrettKinny/StackChan@dotty`), remote config, and server-side OTA assets
- `personas/` — swappable robot persona prompts
- `hassio/dotty/` — Home Assistant App packaging (`config.yaml`, `Dockerfile.base`, `Dockerfile`, s6-overlay `rootfs/`, and synced `app/` mirror; maintain parity with `scripts/sync-haos.sh`)
- `hassio/jane-camera-bridge/` — Standalone Home Assistant App giving Jane bi-directional MQTT PTZ/still agency over Home Assistant Tapo cameras (zero dependency on Dotty; independent of `scripts/sync-haos.sh`)
- `docs/` — technical reference (architecture, hardware, protocols, voice pipeline, troubleshooting)

## Make Targets

Run `make help` for the full list. Key targets:

- `make test` — run Python unit tests with coverage gate
- `make lint` — run `ruff check .`
- `make check` — run lint + tests
- `make sync-haos` — sync app source into `hassio/dotty/app/` and verify parity
- `make verify-firmware` — build firmware in the ESP-IDF container and compute SHA256 checksums

## Common Maintenance Tasks

- **Change TTS voice**: Set `wyoming_tts_voice` in the Dotty HAOS App configuration (e.g. `en_US-bobby-medium`, staged into `/share/piper/` via `scripts/stage-haos-piper-voice.py`) and restart the App.
- **Change system prompt**: Edit `persona_name` / `custom_prompt` in HAOS App options or mount `/share/dotty/.config.yaml`.
- **Sync HA App mirror**: `scripts/sync-haos.sh` (verify parity with `scripts/sync-haos.sh --check`) after editing `bridge.py`, `bridge/`, `dotty-behaviour/`, `custom-providers/`, `personas/`, `songs/`, or `dances.py`.

## Firmware iteration

The `firmware/` directory at the root of this repo is a **git submodule** that pins a release of the StackChan firmware fork (`BrettKinny/StackChan` @ `dotty`). It exists so the public repo has a reproducible firmware-version pointer; updating it is a *release* action, not a development action. The build commands below operate inside that submodule and are appropriate for users who only have this repo cloned.

If you maintain a separate firmware checkout for active development (recommended for non-trivial firmware work — keeps the submodule clean and avoids accidental commits into a release pin), point the same `docker run` invocations at that checkout instead and bump the submodule pointer here only when cutting a release.

Build + flash the StackChan firmware locally with the cached IDF container — no GHA round-trip needed for dev cycles.

```bash
cd firmware/firmware

# Build (≈5 min cold, faster incremental). fetch_repos.py clones
# upstream xiaozhi-esp32 v2.2.4 and applies patches/xiaozhi-esp32.patch.
docker run --rm -v "$PWD:/project" -w /project \
  espressif/idf:v5.5.4 bash -lc \
  'git config --global --add safe.directory "*" && python fetch_repos.py && idf.py build'

# USB-C flash (device shows up as /dev/ttyACM0).
docker run --rm -v "$PWD:/project" -w /project \
  --device=/dev/ttyACM0 espressif/idf:v5.5.4 \
  bash -lc 'idf.py -p /dev/ttyACM0 -b 921600 flash'
```

Gotchas hit in real sessions:

- **CMake GLOB cache**: when adding a new `.cpp/.h` under `main/stackchan/`, `idf.py build` will *silently* not compile it and you'll get a linker error like `undefined reference to '...'`. Force a reconfigure with `touch main/CMakeLists.txt` then rebuild — or run `idf.py reconfigure` once.
- **`%lld` printf**: ESP-IDF newlib's printf doesn't reliably honour `%lld` in this build. Use `%.0f` with a `double` cast for >32-bit integers, or manually split the value.
- **Upstream xiaozhi-esp32 changes** go through `firmware/firmware/patches/xiaozhi-esp32.patch`, not directly into the working tree (which `fetch_repos.py` re-fetches). After editing the upstream tree locally for a build, regenerate with `git -C firmware/firmware/xiaozhi-esp32 diff HEAD > firmware/firmware/patches/xiaozhi-esp32.patch`. Verify the patch applies cleanly to a fresh `v2.2.4` checkout before committing.
- **`/dev/ttyACM0` disappears** after a hard reset / power cycle; if `docker run` complains "no such file", either re-plug the USB-C cable or wait for the device to finish booting back into the JTAG-Serial endpoint.

## Ambient perception layer (Phase 1)

Forward-looking modes (face-detected greeting, sound-direction head-turn, future curiosity / boredom mode) all subscribe to a single perception event bus in `dotty-behaviour`. Producers are firmware-resident and emit JSON `event` frames over the WS:

```json
{"type":"event","name":"face_detected","data":{}}
{"type":"event","name":"face_lost","data":{}}
{"type":"event","name":"sound_event","data":{"direction":"left","balance":0.997,"energy":1807933247}}
```

Plumbing:

- **Firmware emit**: `Application::SendEvent(name, data_json)` in upstream `application.cc` (lazy-opens the WS via `OpenAudioChannel()` because xiaozhi WS is otherwise session-scoped — without lazy-open, perception events from idle silently drop).
- **xiaozhi-server relay**: custom override at `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` adds an `EventTextMessageHandler` that POSTs each event frame to `dotty-behaviour`'s `/api/perception/event`.
- **dotty-behaviour bus**: the perception event bus + per-device state live in `dotty-behaviour` (`perception/state.py`, `perception/snapshot.py`).
- **Consumers** (`dotty-behaviour/consumers/`): `face_greeter` (Hi! greeting via `/xiaozhi/admin/inject-text`), `sound_turner` (head-turn via `/xiaozhi/admin/set-head-angles`), `face_lost_aborter` (TTS abort when audience walks away), and six more — see `dotty-behaviour/README.md`.

WS lifecycle is the structural fact most easily forgotten: **xiaozhi only opens the WS during a conversation**, not persistently. Anything that needs to fire a server-bound event from idle has to either (a) trigger `OpenAudioChannel()` first or (b) accept that events are session-only. Producer A and B both assume (a) — done in `SendEvent`.

The Phase 4 firmware **StateManager** (`firmware/main/stackchan/modes/state_manager.{h,cpp}`) is a producer too — it emits `state_changed` on every mutex-state transition (`idle / talk / story_time / security / sleep / dance`) so `dotty-behaviour` consumers can gate behaviour on state. `dotty-behaviour` tracks per-device `current_state` from those events.

## States, toggles & LEDs

`docs/modes.md` is the **authoritative source** for the six-state mutex (`idle / talk / story_time / security / sleep / dance`), the orthogonal toggles (`kid_mode`, `smart_mode`), the LED contract (state arc on left ring 0-5; face-state / kid / smart / listening indicators on right ring 6 / 8 / 9 / 11 with reserved pixels at 7 / 10 — all six right-ring pixels owned by StateManager and re-asserted at 5 Hz), the voice-phrase triggers, and the per-state backing-architecture (which states use the pi agent vs direct OpenRouter). When adding behaviour that responds to or changes Dotty's mode, read modes.md first — don't reinvent.

## Deeper reference

For hardware specs, protocol details, model internals, latent capabilities, and the behavioural mode + LED contract, see [`docs/README.md`](./docs/README.md) and its linked files (`architecture.md`, `hardware.md`, `voice-pipeline.md`, `brain.md`, `protocols.md`, `modes.md`, `latent-capabilities.md`, `references.md`).

## Tech Stack Refs

- xiaozhi-esp32-server: https://github.com/xinnan-tech/xiaozhi-esp32-server
- xiaozhi-esp32 firmware (upstream): https://github.com/78/xiaozhi-esp32
- StackChan upstream (hardware + base firmware): https://github.com/m5stack/StackChan
- Dotty firmware fork (the pinned build source): https://github.com/BrettKinny/StackChan/tree/dotty
- Emotion protocol: https://xiaozhi.dev/en/docs/development/emotion/

## Agent skills

### Physical Dotty A/V testing

For black-box voice tests that play a workstation TTS prompt to the physical
robot while recording its visible and audible response, read and follow
`skills/dotty-av-test/SKILL.md`. The canonical harness is
`scripts/dotty-av-test.sh` and the operator guide is
`docs/dotty-av-tests.md`. Calibrate speaker volume with the human before
playback, keep recordings local unless explicitly asked to share them, and
report capture, audible playback, and robot response as separate outcomes.

### Issue tracker

Issues live as GitHub issues on `BrettKinny/dotty-stackchan` (the `origin` remote), managed via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Five canonical triage roles use their default label strings (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), orthogonal to the existing `status:*` / `area:*` labels. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.
