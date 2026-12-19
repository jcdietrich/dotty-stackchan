---
title: Slim HAOS-Native Runtime and Audio Offload - Plan
date: 2026-12-19
type: refactor
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-brainstorm
execution: code
---

# Slim HAOS-Native Runtime and Audio Offload - Plan

## Goal Capsule

- **Objective:** Refactor the Dotty StackChan Home Assistant App (Area A) into a slim, single-Python HAOS-only runtime that offloads both ASR (`core_whisper`) and TTS (`core_piper` with `en_US-bobby-medium` via `/share/piper/`) to Home Assistant's native Wyoming add-ons, drops PyTorch/local audio models and MIDI song synthesis, and cleans up obsolete non-HAOS scripts and docs.
- **Product Authority:** This plan owns Area A (slim HAOS-native runtime, Wyoming audio offload, and non-HAOS cleanup) only. Surrounding areas — native HA device entities via MQTT Discovery (Area B), retiring overlapping dashboard/scheduler services (Area C), and replacing the upstream Xiaozhi protocol layer — are contextual candidates and are not active scope.
- **Open Blockers:** None. All product and planning decisions are settled; execution-time unknowns are captured under Deferred Implementation Notes.
- **Product Contract preservation:** Product Contract unchanged.

---

## Product Contract

### Summary

Dotty StackChan becomes a HAOS-only App running on a single slim Python runtime that offloads speech-to-text to Home Assistant's `core_whisper` and text-to-speech to Home Assistant's `core_piper` (serving Dotty's `en_US-bobby-medium` voice from HAOS `/share/piper/`). Removing PyTorch, local ASR/TTS models, dual Python runtimes, and MIDI synthesis (`fluidsynth`) shrinks the container image and App rebuild times dramatically while keeping the proven Xiaozhi device protocol layer intact. Obsolete non-HAOS deployment scripts, Docker Compose stacks, and standalone setup docs are retired so the repository reflects Home Assistant OS as the sole runtime target.

### Problem Frame

The current HAOS App packages upstream `ghcr.io/xinnan-tech/xiaozhi-esp32-server` (Python 3.10 + PyTorch + FunASR) alongside a second Python 3.12 virtualenv (`/opt/dotty-venv`), `faster-whisper`, `piper-tts`, and `fluidsynth` + `fluid-soundfont-gm`. On an 11.7 GB HAOS host (`jarvis`), loading local `FunASR` spiked RSS to ~2.98 GB and triggered Linux global OOM kills every ~15 seconds, while App updates took 10+ minutes due to the multi-GB base image pull. Meanwhile, the HAOS host already runs `core_whisper` and `core_piper` natively, and the repo still carries standalone Docker/Mac deployment scripts and docs that no longer match how Dotty is operated.

### Key Decisions

- **Slim single-Python runtime over upstream Xiaozhi protocol layer** (session-settled: user-directed — chosen over minimal offload on current base and immediate full Xiaozhi rewrite: delivers fast builds and low RAM immediately while leaving a clean seam to replace Xiaozhi after Areas B & C). Governs R1, R2, R5, R6, R11.
- **Hard dependency on HAOS Wyoming add-ons (`core_whisper` and `core_piper`)** (session-settled: user-directed — chosen over keeping local Piper ONNX or standalone ASR fallbacks: eliminates duplicate models and PyTorch/ONNX ASR bloat permanently). Governs R1, R2, R3, R4, R11.
- **Host custom `en_US-bobby-medium` voice in HAOS `/share/piper/`** (session-settled: user-directed — chosen over bundling local Piper or switching away from Dotty's voice: preserves Dotty's voice while delegating synthesis to `core_piper`). Governs R3, R4.
- **Drop MIDI song synthesis (`fluidsynth` and `mido`)** (session-settled: user-directed — chosen over keeping ~150 MB of soundfont/synth packages for unused `.mid` files: `songs/` contains no audio assets today). Governs R5, R7, R11.
- **Move all-in to Home Assistant OS and clean up non-HAOS scripts and docs** (session-settled: user-directed — chosen over leaving standalone Docker Compose/deploy scripts untouched: keeps the repo aligned with its single runtime target while preserving local macOS unit tests). Governs R8, R9, R10.

<!-- ce-section: work-relationships -->
### How This Work Fits Together

This plan owns **Area A (Slim HAOS-native runtime and audio offload)**. The broader HAOS-native refactor breakdown below is the current understanding, not a committed roadmap; later plans may revise, split, merge, or discard these candidates.

- **Area A (this plan):** Slim single-Python HAOS App, Wyoming ASR & TTS offload (`core_whisper` + `core_piper`), ONNX SileroVAD, drop MIDI synthesis, and remove non-HAOS scripts/docs.
  - **Enables** faster iteration on Area B and Area C by cutting HAOS App update times from 10+ minutes to under a minute.
- **Area B (candidate, next):** Expose Dotty as a native Home Assistant device via MQTT Discovery on `core_mosquitto` (`idle`/`talk`/`sleep` state, `kid_mode`/`smart_mode` switches, mood/dance/say/photo actions, presence sensors).
  - **Can proceed independently of** Area A, though running after Area A benefits from fast rebuilds.
  - **Enables** Area C by providing native HA entities and controls.
- **Area C (candidate, after Area B):** Retire overlapping services and custom loops (`bridge.py` Ingress dashboard, custom `SleepScheduler`, `wttr.in`/`gws` calendar polling) in favor of HA Core automations, entities, and Lovelace dashboards.
  - **Depends on** Area B for native HA entity coverage before retiring `bridge.py` controls.
- **Purpose-built HAOS voice gateway (candidate, after Areas B & C):** Replace upstream `xiaozhi-esp32-server` and its patch overlays with a lean async Python StackChan WS/OTA/MCP gateway.
  - **Depends on** Area A (reuses Wyoming ASR/TTS and ONNX SileroVAD) and benefits from Areas B & C shrinking the required admin/event surface first.

### Requirements

**Wyoming audio offload and custom voice**

- R1. The HAOS App uses Home Assistant's Wyoming Whisper add-on (`core-whisper:10300`, configurable via App options) as its sole speech-to-text backend, with no local ASR model downloads or local ASR engines bundled.
- R2. The HAOS App uses Home Assistant's Wyoming Piper add-on (`core-piper:10200`, configurable via App options) as its sole text-to-speech backend, streaming synthesized speech to StackChan firmware in the expected Opus framing and aborting in-flight TCP synthesis immediately on barge-in.
- R3. Dotty's custom `en_US-bobby-medium` voice is hosted in HAOS `/share/piper/` so `core_piper` synthesizes Dotty's existing voice without bundling `piper-tts` or downloading Piper weights inside the Dotty container.
- R4. If `core_whisper` or `core_piper` is unreachable at boot (HAOS add-on startup order is not guaranteed), Dotty starts cleanly without crash-looping, retries per voice turn, surfaces an actionable error in logs and the dashboard when either add-on or `en_US-bobby-medium` is missing, and fails loudly rather than silently substituting an unintended Piper voice.

**Slim single-Python runtime and VAD**

- R5. The Dotty HAOS App base image runs all three supervised services (`xiaozhi-server`, `dotty-behaviour`, `bridge.py`) on one slim Python 3.12 runtime without PyTorch, FunASR, `faster-whisper`, `piper-tts`, `mido`, `fluidsynth`, or `fluid-soundfont-gm`.
- R6. Voice activity detection (`SileroVAD`) runs without PyTorch (using lightweight ONNX Runtime) so end-of-utterance segmentation and wake-word handoff preserve existing accuracy without OOM risk.
- R7. MIDI song synthesis is removed cleanly from the voice server and dashboard without breaking non-MIDI pre-rendered audio playback (such as `purr.opus` or future `.opus`/`.mp3`/`.wav` assets).

**HAOS-only repository cleanup and local testability**

- R8. Obsolete non-HAOS deployment scripts, standalone Docker Compose stacks, and retired standalone-host setup documentation are removed or updated so the repository documents Home Assistant OS as the sole runtime target.
- R9. Firmware build/flash workflows (`firmware/`, `nvs_set_ota_url.py`) and local macOS unit test execution (`pytest` and firmware host C++ tests) remain fully functional after the cleanup.
- R10. The HAOS App manifest (`hassio/dotty/config.yaml`), option translator (`options_to_config.py`), init/provisioning scripts, and synced mirror (`hassio/dotty/app/`) stay in parity (`scripts/sync-haos.sh --check` passes), removing legacy `FunASR`/`WhisperLocal`/`LocalPiper`/`OpenaiCompatTTS`/`EdgeTTS`/`StreamingEdgeTTS` options, retiring default `repo_url` live-pull from `main` (empty default), and sequencing legacy provider removal so running `v0.1.6` installs cannot live-pull broken symlinks before upgrading.

**Operational targets**

- R11. On the target HAOS host (`jarvis`), the slimmed App container stays under 300 MB steady-state RAM with zero OOM kills, reduces the base image size from ~6+ GB to under 600 MB, completes incremental HAOS App updates in under 2 minutes, and keeps Wyoming TTS time-to-first-audio under 1.0 s with no regression in ASR round-trip responsiveness.

### Key Flows

- F1. End-to-end voice turn over HAOS Wyoming add-ons
  - **Trigger:** User wakes Dotty on StackChan hardware and speaks a turn.
  - **Actors:** User, StackChan firmware, Dotty HAOS App (`xiaozhi-server`), HAOS `core_whisper`, Sweetheart Core, HAOS `core_piper`.
  - **Steps:** StackChan streams Opus audio to `xiaozhi-server`; ONNX SileroVAD segments speech; `wyoming_asr` sends PCM to `core-whisper:10300` and receives transcript; `OpenAICompat` streams response from Sweetheart Core; `wyoming_tts` requests synthesis from `core-piper:10200` using `en_US-bobby-medium` and streams Opus back to StackChan.
  - **Covered by:** R1, R2, R3, R6.

- F2. Custom voice setup and HAOS App upgrade
  - **Trigger:** User upgrades `5a3f4018_dotty` in Home Assistant after placing `en_US-bobby-medium` in `/share/piper/`.
  - **Actors:** HAOS administrator, Home Assistant Supervisor, `core_piper`, `5a3f4018_dotty`.
  - **Steps:** Supervisor pulls/builds the slim single-Python image; `dotty-init.sh` translates options without downloading ASR or TTS models; all three s6 services start on the shared Python 3.12 runtime and pass health checks.
  - **Covered by:** R3, R4, R5, R10, R11.

### Acceptance Examples

- AE1. Voice round-trip with `en_US-bobby-medium` via Wyoming
  - **Covers:** R1, R2, R3, R6, R11
  - **Given** `core_whisper` and `core_piper` (with `en_US-bobby-medium` in `/share/piper/`) are running on HAOS and `5a3f4018_dotty` is started on the slim image.
  - **When** the user wakes Dotty and asks a question.
  - **Then** `core_whisper` transcribes the speech, Sweetheart Core replies, and `core_piper` starts speaking the reply in Dotty's `en_US-bobby-medium` voice within 1.0 s time-to-first-audio with no local ASR/TTS model loaded in Dotty.

- AE2. Mid-speech barge-in cancellation over Wyoming TTS
  - **Covers:** R2
  - **Given** Dotty is actively speaking a multi-sentence reply synthesized via `core_piper`.
  - **When** the user interrupts Dotty mid-sentence (wake word or tap).
  - **Then** `wyoming_tts` aborts the in-flight TCP synthesis immediately and StackChan transitions cleanly back to `LISTENING` without playing stale audio chunks.

- AE3. Resilient boot and clear diagnosis when Wyoming add-ons or custom voice are missing
  - **Covers:** R4
  - **Given** `core_whisper` or `core_piper` is stopped at boot, or `en_US-bobby-medium` is missing from `/share/piper/`.
  - **When** `5a3f4018_dotty` starts and receives a voice turn.
  - **Then** all three s6 services boot without crash-looping, logs and the dashboard surface an actionable error naming the unreachable add-on or missing voice, and Dotty does not silently substitute another Piper voice.

- AE4. Slim footprint and fast HAOS update
  - **Covers:** R5, R11
  - **Given** the slim base image is built and published.
  - **When** `5a3f4018_dotty` is updated and runs idle + active voice turns on `jarvis`.
  - **Then** the container uses under 300 MB steady-state RAM, triggers zero OOM kills, and has no PyTorch, FunASR, `faster-whisper`, `piper-tts`, or `fluidsynth` installed.

- AE5. Graceful handling without MIDI synthesis
  - **Covers:** R7
  - **Given** `fluidsynth` and `mido` are removed from the container.
  - **When** Dotty plays `purr.opus` (petting her head) or receives a `play_song` request.
  - **Then** `purr.opus` plays normally and MIDI synthesis is absent without crashing the server or dashboard.

- AE6. Clean HAOS-only repo with working local tests
  - **Covers:** R8, R9, R10
  - **Given** non-HAOS deployment scripts, Compose stacks, and standalone docs have been cleaned up.
  - **When** a developer runs `./scripts/sync-haos.sh --check` and the local `pytest` + firmware host unit test suites on macOS.
  - **Then** all checks pass and top-level docs (`README.md`, `CLAUDE.md`, `hassio/dotty/DOCS.md`) reflect HAOS as the sole runtime.

### Scope Boundaries

- **Deferred for later:**
  - Native Home Assistant device exposure via MQTT Discovery (`core_mosquitto`) — Area B.
  - Retiring `bridge.py` Ingress dashboard, custom `SleepScheduler`, and `wttr.in`/`gws` calendar polling into HA Core — Area C.
  - Replacing upstream `xiaozhi-esp32-server` with a purpose-built StackChan WS/OTA/MCP gateway — after Areas B & C.
- **Outside this work unit:**
  - ESP32-S3 StackChan firmware changes.
  - Changes to `hassio/jane-camera-bridge/` (independent HAOS App).
  - Changes to `core_whisper` or `core_piper` upstream add-on code.

### Outstanding Questions

- **Deferred to Planning:** Exact inventory of non-HAOS files/directories to delete vs. archive (e.g., root `docker-compose.yml`, `dotty-pi/`, `dotty-pi-ext/`, `scripts/deploy-*.sh`, `bridge/Dockerfile`, `dotty-behaviour/Dockerfile`, legacy standalone docs) so nothing needed by firmware builds, HAOS sync, or unit tests is accidentally removed.
- **Deferred to Planning:** How `en_US-bobby-medium` `.onnx` + `.onnx.json` are copied to `/share/piper/` on `jarvis` (one-time copy from existing `/data/dotty/models/piper/` vs. documented download command) and how `core_piper` selects the voice name in Wyoming `synthesize` requests.
- **Deferred to Planning:** Upstream `xiaozhi-esp32-server` import audit on Python 3.12 without PyTorch — specifically replacing `torch.hub.load` SileroVAD with ONNX Runtime and stubbing/skipping any eager upstream imports of removed packages.
- **Deferred to Planning:** Handling existing HAOS installations upgrading from `v0.1.6` whose saved `options.json` still contains `asr_module: FunASR` or `tts_module: LocalPiper` (graceful migration/coercion vs. schema update).

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Pure-stdlib async Wyoming TTS provider mirroring `wyoming_asr.py`** (session-settled: user-directed — chosen over keeping local Piper ONNX or adding external `wyoming` PyPI package: zero extra deps, consistent wire framing, immediate TCP abort on barge-in). Governs R2, R3, R4.
  - Subclasses Xiaozhi's `TTSProviderBase` in `SINGLE_STREAM` mode at 24 kHz / 60 ms Opus (`2880` bytes/frame). Sends `synthesize` with `voice.name = "en_US-bobby-medium"` (configurable), reads `audio-start` + `audio-chunk` + `audio-stop`, resamples Piper's native rate (22050 Hz) to 24000 Hz using `numpy.interp` (zero `scipy`), and polls `conn.client_abort`, `tts_stop_request`, and `conn.stop_event` on every chunk read — closing the TCP `StreamWriter` immediately on barge-in.
- KTD2. **Shared Wyoming health probe & dashboard degraded-state surface** — Governs R4.
  - Both `wyoming_asr` and `wyoming_tts` never crash-loop on boot when `core-whisper:10300` or `core-piper:10200` is unreachable; they log actionable warnings and retry per turn. `bridge/dashboard.py` (`/ui/status-strip` and `/ui/host/server`) performs a lightweight non-blocking Wyoming `describe` probe against both endpoints (checking TCP reachability and verifying the configured Piper voice appears in `core_piper`'s advertised voice list) and renders `warn`/`bad` with the missing add-on or voice name rather than silently falling back to another voice.
- KTD3. **ONNX Runtime SileroVAD replacing PyTorch `torch.hub.load`** (session-settled: user-directed — chosen over keeping PyTorch for VAD alone: eliminates ~2.5 GB of PyTorch/torchaudio from the base image). Governs R5, R6, R11.
  - Adds `custom-providers/vad/silero_onnx.py` wrapping `onnxruntime.InferenceSession` over the baked `silero_vad.onnx` weights (~2 MB) with per-session LSTM state reset across turns, matching upstream `SileroVAD` threshold and silence-duration behavior.
- KTD4. **Single Python 3.12 slim base image (`python:3.12-slim`) with pinned upstream Xiaozhi `v0.9.3` source** — Governs R5, R11.
  - Replaces `FROM ghcr.io/xinnan-tech/xiaozhi-esp32-server` and the dual Python 3.10 + `/opt/dotty-venv` split in `hassio/dotty/Dockerfile.base` with `python:3.12-slim`, installing only the minimal system packages (`libopus0`, `ffmpeg` or static audio-capable `ffmpeg`, `ca-certificates`, `curl`, `git`, `jq`, `xz-utils`) plus s6-overlay v3 and one shared `uv`-installed Python 3.12 environment (`onnxruntime`, `numpy`, `opuslib-next`, `pydub`, `websockets`, `aiohttp`, `fastapi`, `uvicorn`, etc. — no `torch`, `funasr`, `faster-whisper`, `piper-tts`, `scipy`, `mido`, `fluidsynth`, `fluid-soundfont-gm`). Upstream `xiaozhi-esp32-server` `v0.9.3` source is fetched at pinned tag/commit into `/opt/xiaozhi-esp32-server` during base image build.
- KTD5. **Drop `scipy` cleanly using `pydub` native resampling and `numpy.interp`** — Governs R5, R7, R11.
  - Removing `piper_local.py` and `_encode_midi_to_opus` leaves only two runtime `scipy` imports (`custom-providers/xiaozhi-patches/http_server.py` and `receiveAudioHandle.py`), both of which already hold a `pydub.AudioSegment` and switch to `.set_frame_rate(target_rate)` — saving ~120 MB unpacked in the slim base image.
- KTD6. **One-time `/share/piper/` custom voice staging with metadata normalization** (session-settled: user-approved — chosen over granting Dotty `share:rw`: keeps `/share` read-only for Dotty while fixing `en_US-bobby-medium.onnx.json`'s `audio.quality: "training_folder"` / minimal `language` metadata so `core_piper` registers and advertises the voice cleanly). Governs R3.
- KTD7. **Rollout-safe legacy retirement and HAOS-only CI/repo cleanup** (session-settled: user-approved — chosen over leaving standalone Compose/Pi stacks in-repo: aligns CI, docs, and scripts with HAOS as the sole runtime while preserving firmware and local macOS tests). Governs R8, R9, R10.
  - `hassio/dotty/config.yaml` sets `repo_url: ""` by default before legacy provider files are deleted, and `options_to_config.py` coerces any saved legacy `asr_module` (`FunASR`, `WhisperLocal`) to `Wyoming` and legacy `tts_module` (`LocalPiper`, `OpenaiCompatTTS`, `EdgeTTS`, `StreamingEdgeTTS`) to `Wyoming` with a logged deprecation warning so upgrading from `v0.1.6` is zero-touch. Root duplicate `receiveAudioHandle.py` is removed after redirecting the 6 unit tests to `custom-providers/xiaozhi-patches/receiveAudioHandle.py`.

### High-Level Technical Design

#### Component Topology (HAOS Internal Network)

```mermaid
flowchart TB
  SC["StackChan ESP32-S3<br/>(LAN WiFi)"] <-->|"WS :8000 · OTA :8003"| XZ["xiaozhi-server<br/>(Python 3.12 · ONNX SileroVAD)"]
  subgraph DOTTY["5a3f4018_dotty (single Python 3.12 · <300 MB RAM)"]
    XZ <-->|"HTTP :8090 / :8003"| BH["dotty-behaviour<br/>(FastAPI :8090)"]
    BR["bridge.py<br/>(Ingress :8081 · Wyoming health probe)"] <-->|"HTTP :8003 / :8090"| XZ
  end
  XZ <-->|"Wyoming TCP :10300"| WH["core_whisper<br/>(HAOS Whisper add-on)"]
  XZ <-->|"Wyoming TCP :10200"| PP["core_piper<br/>(HAOS Piper + /share/piper/bobby)"]
  XZ <-->|"OpenAI HTTP :11434"| SW["Sweetheart Core<br/>(LLM + Memory)"]
  BR -.->|"Wyoming describe probe"| WH
  BR -.->|"Wyoming describe probe"| PP
```

#### Voice Turn & Mid-Speech Barge-In Sequence

```mermaid
sequenceDiagram
  participant SC as StackChan
  participant XZ as xiaozhi-server (ONNX VAD)
  participant WH as core_whisper :10300
  participant SW as Sweetheart Core
  participant PP as core_piper :10200

  SC->>XZ: Opus audio frames (LISTENING)
  XZ->>XZ: ONNX SileroVAD detects utterance end
  XZ->>WH: transcribe -> audio-start -> audio-chunk* -> audio-stop
  WH-->>XZ: transcript {text}
  XZ->>SW: OpenAI-compat chat stream
  SW-->>XZ: streamed sentences
  XZ->>PP: synthesize {text, voice: en_US-bobby-medium}
  loop Until audio-stop or client_abort
    PP-->>XZ: audio-chunk (22050 Hz PCM)
    XZ->>XZ: resample 24 kHz + 60 ms Opus frame
    XZ-->>SC: Opus audio frame
  end
  Note over SC,PP: On barge-in (client_abort=True), XZ closes TCP writer to PP immediately and flushes queue
```

### System-Wide Impact

- **HAOS Supervisor & Base Image CI:** `.github/workflows/build-dotty-base.yml` builds and publishes the new `python:3.12-slim`-based `ghcr.io/jcdietrich/dotty-base:{amd64,aarch64}` image. Subsequent HAOS App updates (`v0.2.0`) pull the slim base instead of the 6 GB PyTorch image.
- **Upgrading existing `v0.1.6` installs:** Retiring default `repo_url` live-pull prevents running `v0.1.6` containers from pulling incompatible provider deletions; `options_to_config.py` coerces legacy `FunASR`/`WhisperLocal`/`LocalPiper`/remote TTS options cleanly to `Wyoming`.
- **Developer & CI workflows:** `.github/workflows/ci.yml` and `Makefile` drop `yaml-lint` (on deleted Compose templates), `compose-validate`, `config-parse`, and `pi-ext-tests`, keeping `lint`, `python-tests`, `docs-links`, and firmware build/test targets green.
- **Independent HAOS App untouched:** `hassio/jane-camera-bridge/` has zero shared runtime files and remains unaffected.

### Risks & Dependencies

| Risk | Severity | Mitigation |
|---|---|---|
| `en_US-bobby-medium.onnx.json` (`audio.quality: "training_folder"`, minimal `language` object) rejected by `wyoming-piper` in `/share/piper/` | High | Test live on `jarvis` against `core_piper` during U1/U4; normalize `audio.quality` to `"medium"` and populate standard `language` metadata fields when staging `/share/piper/en_US-bobby-medium.onnx.json`. |
| Upstream `xiaozhi-esp32-server` v0.9.3 has eager `import torch` or Python 3.10-only imports when run on Python 3.12 without PyTorch | High | Audit startup import graph in U3/U4 and verify container boot + voice turn in Docker locally before publishing `dotty-base`. |
| Unpacked Debian `ffmpeg` (~260–310 MB) pushes unpacked base image close to 600 MB | Medium | Drop `scipy` (~120 MB saved), use `--no-install-recommends` or minimal audio-only `ffmpeg`, and measure both compressed GHCR pull size and unpacked `docker images` size in U4. |
| Running `v0.1.6` on `jarvis` restarts mid-PR and live-pulls deleted legacy providers from `main` | High | Sequence rollout per KTD7: land U4 (`repo_url: ""` default) and upgrade `jarvis` before U5 deletes legacy providers on `main`, OR land U1–U5 in one release where `jarvis` is updated immediately after push. |

### Deferred Implementation Notes

- Exact helper module structure for sharing `_send_event`/`_read_event` between `wyoming_asr.py` and `wyoming_tts.py` (can either duplicate the ~30-line framing helpers to keep each provider self-contained under Xiaozhi's single-file symlink layout, or put a shared module under `core/utils/`).
- Exact `silero_vad.onnx` download URL/checksum pinning in `Dockerfile.base` (official `snakers4/silero-vad` v5 ONNX release).
- Whether `tests/test_dotty_doctor_models.py` and `scripts/dotty_doctor.py` are updated to check HAOS Wyoming endpoints or retired alongside standalone `make doctor`.

---

## Implementation Units

### U1. Wyoming TTS provider (`wyoming_tts.py`) and degraded Wyoming health surface

- **Goal:** Implement the pure-stdlib async Wyoming TTS provider (`core-piper:10200`) with immediate barge-in TCP abort and missing-voice error handling, and expose live Wyoming ASR/TTS reachability and voice availability in the dashboard status strip and server detail modal.
- **Requirements:** R1, R2, R3, R4, R11 (F1, AE1, AE2, AE3)
- **Dependencies:** None
- **Files:**
  - Create `custom-providers/tts/wyoming_tts.py`
  - Modify `custom-providers/asr/wyoming_asr.py` (ensure startup never crash-loops if unreachable; log clear actionable error on connection failure)
  - Modify `bridge/dashboard.py` (add non-blocking Wyoming `describe` probe for `core-whisper` and `core-piper`, verify configured voice in `core_piper` voice list, replace hardcoded `LocalPiper`/`SenseVoice` labels in `/ui/host/server`, surface degraded `warn`/`bad` state in `/ui/status-strip`)
  - Modify `bridge/templates/status_strip.html` (render degraded Wyoming reason tooltip/badge when `warn`/`bad`)
  - Create `tests/test_wyoming_tts.py`
  - Create `tests/test_wyoming_health_ui.py`
- **Approach:**
  1. Implement `TTSProvider(TTSProviderBase)` per KTD1 using `InterfaceType.SINGLE_STREAM`, `24000 Hz` 60 ms Opus framing via `OpusEncoderUtils`, `numpy.interp` resampling when Piper returns a non-24 kHz rate (e.g., 22050 Hz), and explicit `voice.name` in the Wyoming `synthesize` event.
  2. Before synthesis and on every incoming Wyoming `audio-chunk`, check `conn.client_abort`, `tts_stop_request`, and `conn.stop_event`; on abort, close the TCP `StreamWriter` immediately and stop pushing frames.
  3. On startup and on synthesis error, verify/handle missing `en_US-bobby-medium` loudly (log explicit error naming the missing voice and `/share/piper/` rather than falling back to another Piper voice; never crash the s6 process on transient connection refusal per KTD2).
  4. In `bridge/dashboard.py`, add cached/short-timeout (1–2 s) Wyoming `describe` probes for `WYOMING_ASR_HOST`/`PORT` and `WYOMING_TTS_HOST`/`PORT` so `/ui/status-strip` and `/ui/host/server` reflect real Wyoming health and voice presence.
- **Execution note:** Implement `wyoming_tts.py` test-first against an in-process mock async TCP Wyoming server before touching `bridge/dashboard.py`.
- **Patterns to follow:** `custom-providers/asr/wyoming_asr.py` (Wyoming JSONL framing + retry), `custom-providers/piper_local/piper_local.py` (`TTSProviderBase` queue/Opus contract), `tests/test_wyoming_asr.py` (in-process async TCP mock server).
- **Test scenarios:**
  - Covers AE1. Happy path: mock Wyoming Piper server receives `synthesize` with `voice.name = "en_US-bobby-medium"`, streams 22050 Hz PCM across multiple `audio-chunk` events + `audio-stop`; provider resamples to 24000 Hz and emits valid 60 ms Opus frames to `tts_audio_queue`.
  - Covers AE2. Barge-in cancellation: setting `conn.client_abort = True` mid-stream causes `wyoming_tts` to close the TCP connection immediately and emit no further audio frames after the abort point.
  - Covers AE3. Degraded/error paths: connection refused to `core-piper:10200` logs an actionable error without raising an unhandled crash; Wyoming `error` event (e.g., missing `en_US-bobby-medium`) fails loudly without retrying with an empty/default voice name.
  - Edge case: empty or emoji-only text skips network round-trip cleanly and preserves `SentenceType.LAST` queue semantics.
  - Covers AE3 (dashboard): `/ui/status-strip` and `/ui/host/server` report healthy when both mock Wyoming servers advertise expected services + voice, and report degraded with actionable message when `core-piper` is unreachable or omits `en_US-bobby-medium`.
- **Verification:** `tests/test_wyoming_tts.py` and `tests/test_wyoming_health_ui.py` pass locally on macOS; mock barge-in test confirms TCP socket closes before server finishes streaming.

### U2. Remove MIDI synthesis and `scipy` resampling from Xiaozhi patches and dashboard

- **Goal:** Remove all runtime `mido`, `fluidsynth`, and `scipy` dependencies from Xiaozhi audio asset handling and the dashboard songs UI while keeping non-MIDI audio playback (`purr.opus`, `.opus`/`.ogg`/`.wav`/`.mp3`) working cleanly.
- **Requirements:** R5, R7, R11 (AE5)
- **Dependencies:** None
- **Files:**
  - Modify `custom-providers/xiaozhi-patches/http_server.py` (remove `_MIDI_EXT` from `_ASSET_OK_EXT`, remove MIDI branch in `_dotty_play_asset`, replace `scipy.signal.resample_poly` with `pydub.AudioSegment.set_frame_rate`)
  - Modify `custom-providers/xiaozhi-patches/receiveAudioHandle.py` (remove `_encode_midi_to_opus` and `FLUID_SOUNDFONT`, remove MIDI dispatch in `_handle_dance` so dances gracefully fall back to silent choreography + spoken intro, replace `scipy.signal.resample_poly` in `_encode_song_to_opus` with `pydub.AudioSegment.set_frame_rate`)
  - Modify `bridge/dashboard.py` (remove `.mid`/`.midi` from `_SONG_OK_EXT`)
  - Modify `bridge/templates/songs.html` (remove `.mid` and standalone Docker `<XIAOZHI_PATH>/songs/` copy)
  - Modify `tests/test_play_asset_route.py` (replace MIDI test + `scipy` sys.modules mocks with non-MIDI `.opus`/`.wav` tests and explicit rejection of `.mid`)
- **Approach:**
  1. Remove `_MIDI_EXT` and `_encode_midi_to_opus` per KTD5 so no runtime code imports `mido`, invokes `fluidsynth`, or imports `scipy`.
  2. In both `http_server.py` and `receiveAudioHandle.py`, chain `.set_frame_rate(target_rate)` on the existing `pydub.AudioSegment` before extracting raw int16 PCM samples.
  3. Confirm `_handle_dance` still executes choreography and falls back to spoken TTS intro when no audio file is present (matching existing `dances.py` behavior).
- **Patterns to follow:** Existing `pydub.AudioSegment` decoding in `custom-providers/xiaozhi-patches/http_server.py` and graceful silent dance fallback in `receiveAudioHandle.py`.
- **Test scenarios:**
  - Covers AE5. Happy path: `purr.opus` (and a sample `.wav`) plays through `/xiaozhi/admin/play-asset` with resampling to 24 kHz using `pydub` alone (assert `scipy` is not imported).
  - Covers AE5. Error/rejection path: requesting a `.mid` file via `/xiaozhi/admin/play-asset` or `POST /ui/actions/play-song` returns a clean 400/unsupported error without crashing.
  - Integration: `_handle_dance` for a registered dance (e.g. `macarena`) runs choreography and spoken intro cleanly with no `.mid` file and no `mido`/`fluidsynth` installed.
- **Verification:** `tests/test_play_asset_route.py` and `tests/test_dance_state_lifecycle.py` pass without `scipy`, `mido`, or `fluidsynth` imported.

### U3. ONNX SileroVAD provider and upstream Xiaozhi Python 3.12 import audit

- **Goal:** Replace PyTorch `SileroVAD` (`torch.hub.load`) with a lightweight ONNX Runtime SileroVAD provider and verify upstream `xiaozhi-esp32-server` v0.9.3 boots cleanly on Python 3.12 with zero PyTorch installed.
- **Requirements:** R5, R6, R11 (AE1, AE4)
- **Dependencies:** U1
- **Files:**
  - Create `custom-providers/vad/silero_onnx.py`
  - Create `tests/test_silero_onnx_vad.py` (mock `onnxruntime.InferenceSession` in unit tests or add `onnxruntime` to `.github/workflows/ci.yml` `python-tests` dependencies)
  - Modify `custom-providers/xiaozhi-patches/` (only if import audit reveals an eager `import torch` or Python 3.10-only import in upstream startup)
- **Approach:**
  1. Implement `VADProvider(VADProviderBase)` in `custom-providers/vad/silero_onnx.py` per KTD3 using `onnxruntime.InferenceSession` over `silero_vad.onnx` (16 kHz, 512-sample chunks, `state` tensor carried per session and reset on session/turn boundary).
  2. Mirror upstream `SileroVAD` config keys (`threshold`, `threshold_low`, `min_silence_duration_ms`, `min_speech_duration_ms`, `model_dir`) so `options_to_config.py` drops in cleanly.
  3. Audit upstream `xiaozhi-esp32-server` v0.9.3 module initialization (`app.py`, `core/utils/modules_initialize.py`, `core/providers/vad/silero.py`, `core/connection.py`) for any eager PyTorch or Python 3.10-only imports so U4's slim image boots cleanly.
- **Patterns to follow:** `custom-providers/asr/sensevoice_onnx.py` (ONNX provider structure) and upstream `core/providers/vad/silero.py` (`VADProviderBase` state machine).
- **Test scenarios:**
  - Happy path: feeding synthetic silence -> speech-like tone -> silence frames triggers voice-active transition above `threshold` and end-of-speech after `min_silence_duration_ms`.
  - Edge case: multi-turn state reset clears LSTM/hidden state cleanly between turns without leaking speech probability into the next turn.
  - Error path: missing `silero_vad.onnx` raises a clear `FileNotFoundError` naming the expected path.
- **Verification:** `tests/test_silero_onnx_vad.py` passes on Python 3.12 without `torch` installed; upstream `xiaozhi-esp32-server` import audit confirms zero unguarded `torch` imports on the Wyoming + ONNX VAD path.

### U4. Slim single-Python 3.12 HAOS base image, App packaging (`v0.2.0`), and `/share/piper/` voice staging

- **Goal:** Rebuild `hassio/dotty/Dockerfile.base` on `python:3.12-slim` (single Python runtime, zero PyTorch/FunASR/faster-whisper/local Piper/fluidsynth/scipy), wire Wyoming TTS + ONNX SileroVAD + `repo_url: ""` rollout safety into `hassio/dotty/`, and add a helper/doc for staging and normalizing `en_US-bobby-medium` into HAOS `/share/piper/`.
- **Requirements:** R1, R2, R3, R4, R5, R6, R10, R11 (F2, AE1, AE3, AE4)
- **Dependencies:** U1, U2, U3
- **Files:**
  - Modify `hassio/dotty/Dockerfile.base` (switch to `python:3.12-slim`, fetch pinned `xiaozhi-esp32-server` `v0.9.3` source + `silero_vad.onnx`, install single shared Python 3.12 env via `uv`, drop PyTorch/FunASR/faster-whisper/piper-tts/scipy/mido/fluidsynth/soundfont and `/opt/dotty-venv`)
  - Modify `hassio/dotty/Dockerfile` (symlink `wyoming_tts.py` and `silero_onnx.py`; remove symlinks to retired legacy ASR/TTS/LLM providers including `pi_voice`)
  - Modify `hassio/dotty/config.yaml` (bump version to `"0.2.0"`, replace `asr_module`/`tts_module` multi-selects with Wyoming host/port/voice options, set `repo_url: ""` default per KTD7)
  - Modify `hassio/dotty/rootfs/usr/bin/options_to_config.py` (emit `VAD: SileroOnnx`, `ASR: Wyoming`, `TTS: Wyoming`; coerce legacy saved `FunASR`/`WhisperLocal`/`LocalPiper`/remote TTS options with deprecation warning; export `WYOMING_ASR_HOST/PORT`, `WYOMING_TTS_HOST/PORT`, `WYOMING_TTS_VOICE` to `.env` for dashboard health probes)
  - Modify `hassio/dotty/rootfs/usr/bin/dotty-init.sh` (update `/opt/dotty-venv/bin/python3` invocation to shared `python3`; symlink `wyoming_tts.py` and `silero_onnx.py`; remove local model dir symlinks for `SenseVoiceSmall`/`piper`/`whisper-small.en-ct2`)
  - Modify `hassio/dotty/rootfs/usr/bin/fetch_models.sh` (simplify or remove local ASR/TTS model downloads since Wyoming add-ons own models)
  - Modify `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/{xiaozhi-server,dotty-behaviour,dotty-bridge}/run` (point all three services at the single shared Python 3.12 runtime)
  - Modify `.github/workflows/build-dotty-base.yml` (add slim requirements file to trigger paths if introduced)
  - Create `scripts/stage-haos-piper-voice.sh` (or Python helper) for one-time copy + metadata normalization of `en_US-bobby-medium.onnx` + `.onnx.json` into `/share/piper/` on HAOS per KTD6
  - Modify `tests/test_haos_options_to_config.py` and `tests/test_wyoming_asr.py`
- **Approach:**
  1. Build the slim `python:3.12-slim` base image per KTD4 with one shared Python 3.12 environment and baked `silero_vad.onnx`, verifying both compressed and unpacked image sizes against R11 (<600 MB).
  2. Update `config.yaml` (`0.2.0`) and `options_to_config.py` per KTD7 so `Wyoming` is the sole ASR/TTS path, `repo_url` defaults to `""`, and upgrades from `v0.1.6` with legacy options in `options.json` coerce gracefully without failing startup.
  3. Add the voice-staging helper per KTD6 to copy `en_US-bobby-medium` to `/share/piper/` and normalize `audio.quality` + `language` metadata for `wyoming-piper`.
- **Execution note:** Build `hassio/dotty/Dockerfile.base` + `hassio/dotty/Dockerfile` locally via Docker and smoke-test container boot + image size before pushing to trigger GHCR.
- **Patterns to follow:** `hassio/dotty/Dockerfile.base`, `hassio/dotty/rootfs/usr/bin/options_to_config.py`, `tests/test_haos_options_to_config.py`.
- **Test scenarios:**
  - Covers AE4. `options_to_config.py` generates `VAD: SileroOnnx`, `ASR: Wyoming`, `TTS: Wyoming` with configured host/port/voice and exports Wyoming env vars for `bridge.py`.
  - Migration edge case: `options.json` containing legacy `v0.1.6` keys (`asr_module: FunASR`, `tts_module: LocalPiper`) coerces cleanly to `Wyoming` with a stderr warning instead of crashing.
  - Default `repo_url` in `hassio/dotty/config.yaml` is empty `""` (rollout safety per KTD7).
  - Voice metadata normalizer transforms `en_US-bobby-medium.onnx.json` (`audio.quality: "training_folder"`) into valid `wyoming-piper` metadata preserving `sample_rate` and `espeak.voice`.
- **Verification:** `pytest tests/test_haos_options_to_config.py tests/test_wyoming_asr.py tests/test_haos_manifests.py` pass; local Docker build of `Dockerfile.base` + `Dockerfile` boots all 3 s6 services cleanly and measures under 600 MB.

### U5. Non-HAOS repository cleanup (scripts, standalone Docker/Pi stacks, legacy providers, CI & Makefile)

- **Goal:** Remove obsolete standalone Docker/Unraid/Pi-agent stacks, legacy local/remote ASR & TTS providers, and standalone deploy/MIDI scripts; update root `receiveAudioHandle.py` test imports, `Makefile`, `pyproject.toml`, `.github/workflows/ci.yml`, and sync `hassio/dotty/app/`.
- **Requirements:** R8, R9, R10 (AE6)
- **Dependencies:** U4
- **Files:**
  - Delete standalone Docker/Compose/Pi stacks: `Dockerfile`, `docker-compose.yml.template`, `compose.all-in-one.yml`, `compose.local.override.yml`, `.config.yaml.template`, `bridge/Dockerfile`, `bridge/docker-compose.yml`, `dotty-behaviour/Dockerfile`, `dotty-behaviour/docker-compose.yml`, `dotty-pi/`, `dotty-pi-ext/`, `receiveAudioHandle.py`, `session-prompt.md`, `config.json`
  - Delete standalone/MIDI scripts: `scripts/deploy-behaviour.sh`, `scripts/deploy-bridge-unraid.sh`, `scripts/deploy-dotty-pi.sh`, `scripts/dotty-restart`, `scripts/voice-install.sh`, `scripts/voice-catalog.txt`, `scripts/generate-sbom.sh`, `scripts/render_singing_piper.py`, `scripts/render_singing_sinsy.py`, `scripts/postprocess_song.py`
  - Delete legacy providers + their obsolete tests: `custom-providers/pi_voice/`, `custom-providers/piper_local/`, `custom-providers/edge_stream/`, `custom-providers/openai_compat_tts/`, `custom-providers/tier1_slim/`, `custom-providers/asr/fun_local.py`, `custom-providers/asr/whisper_local.py`, `custom-providers/asr/sensevoice_onnx.py`, `tests/test_whisper_hotwords.py`, `tests/test_whisper_no_speech_gate.py`, `tests/test_whisper_noise_close.py`
  - Modify tests referencing root `receiveAudioHandle.py`, `dotty-pi-ext`, or `pi_voice`: `tests/test_no_voice_close_connect.py`, `tests/test_dance_state_lifecycle.py`, `tests/test_barge_in_close.py`, `tests/test_asr_name_corrections.py`, `tests/test_reconnect_state_restore.py`, `tests/test_device_command.py`, `tests/test_openai_compat.py`, `tests/test_output_safety.py`, `tests/test_voice_content_filter.py`, `tests/test_sync_haos.py`, `tests/test_dashboard_feed_and_actions.py` (retire/update `VoiceToolInventoryTests.test_matches_dotty_pi_ext_tools`)
  - Modify `Makefile` (remove `custom-providers/pi_voice/tests/` and standalone targets), `.github/workflows/ci.yml` (remove `custom-providers/pi_voice/tests/`, Compose/Pi jobs, and update `notify-failure` `needs:`), `pyproject.toml` (remove `custom-providers/pi_voice` from coverage sources), `scripts/sync-haos.sh` (verify mirror parity), and refresh `hassio/dotty/app/`
- **Approach:**
  1. Redirect the 6 unit tests that load root `receiveAudioHandle.py` to load `custom-providers/xiaozhi-patches/receiveAudioHandle.py` (the canonical HAOS file) before deleting root `receiveAudioHandle.py`.
  2. Remove standalone Docker/Pi stacks, standalone deploy/MIDI scripts, and retired providers; update the 4 root tests that imported `pi_voice` utilities to test `custom-providers/textUtils.py` and `custom-providers/openai_compat/openai_compat.py` directly.
  3. Trim `Makefile` and `.github/workflows/ci.yml` to HAOS-relevant targets (`lint`, `python-tests`, `docs-links`, `verify-firmware`, `sync-haos`), ensuring `notify-failure` `needs:` matches the updated job list.
  4. Run `scripts/sync-haos.sh` so `hassio/dotty/app/` drops all deleted legacy providers cleanly.
- **Patterns to follow:** `scripts/sync-haos.sh`, `tests/test_sync_haos.py`, `.github/workflows/ci.yml`.
- **Test scenarios:**
  - Covers AE6. `./scripts/sync-haos.sh --check` passes with zero legacy providers in `hassio/dotty/app/custom-providers/`.
  - Covers AE6. Full `pytest tests/` + `dotty-behaviour/tests/` + firmware host C++ unit tests pass locally on macOS after deletion.
  - `ruff check .` passes with zero lint errors on remaining Python files.
- **Verification:** All CI-equivalent checks (`ruff`, `pytest`, `sync-haos.sh --check`, firmware host tests) pass locally on macOS.

### U6. HAOS-only documentation alignment and live `jarvis` bench rollout

- **Goal:** Remove retired standalone docs, update top-level and core docs to reflect Home Assistant OS + Wyoming as the sole runtime, verify doc links and onboarding tests, and validate live end-to-end on `jarvis` + StackChan hardware.
- **Requirements:** R3, R8, R9, R10, R11 (F1, F2, AE1, AE2, AE3, AE4, AE6)
- **Dependencies:** U4, U5
- **Files:**
  - Delete standalone-only docs: `docs/cutover-behaviour.md`, `docs/brain.md`, `docs/llm-backends.md`, `docs/voice-catalog.md`, `docs/observability.md`, `docs/sbom.md`, `docs/cookbook/llama-swap-concurrent-models.md`, `docs/cookbook/run-fully-local.md`, `docs/cookbook/swap-voice.md`
  - Modify core docs: `README.md`, `CLAUDE.md`, `SETUP.md`, `COMPATIBILITY.md`, `hassio/dotty/DOCS.md`, `hassio/dotty/CHANGELOG.md`, `docs/quickstart.md`, `docs/architecture.md`, `docs/voice-pipeline.md`, `docs/troubleshooting.md`, `docs/README.md`, `scripts/README.md`
  - Modify `tests/test_docs_onboarding.py` (update assertions that referenced `dotty-pi-ext` / `make setup` to assert HAOS + firmware workflow instead)
- **Approach:**
  1. Remove standalone-only docs and update all remaining doc cross-links so `lychee` / `docs-links` has zero broken links.
  2. Update `README.md`, `CLAUDE.md`, `SETUP.md`, `hassio/dotty/DOCS.md`, and `hassio/dotty/CHANGELOG.md` (`0.2.0`) to document HAOS as the sole runtime, `/share/piper/` custom voice setup for `en_US-bobby-medium`, and preserved firmware flash / local macOS test workflows.
  3. On `jarvis` (with user confirmation before modifying HAOS): stage `en_US-bobby-medium` into `/share/piper/`, restart `core_piper` and verify `describe` advertises `en_US-bobby-medium`, update `5a3f4018_dotty` to `0.2.0`, measure RAM/image size/update time, and bench-test voice round-trip + mid-speech barge-in + `purr.opus` on StackChan.
- **Execution note:** Verify zero broken links across `*.md` and `docs/*.md` before pushing; secure explicit user confirmation before restarting `core_piper` or updating `5a3f4018_dotty` on `jarvis`.
- **Patterns to follow:** `hassio/dotty/DOCS.md`, `hassio/dotty/CHANGELOG.md`, `tests/test_docs_onboarding.py`.
- **Test scenarios:**
  - Covers AE6. `tests/test_docs_onboarding.py` passes and references no deleted standalone docs.
  - Covers AE1, AE2, AE3, AE4. Live bench on `jarvis` + StackChan confirms `<300 MB` steady-state RAM, `<600 MB` base image, `<2 min` update, `<1.0 s` TTS time-to-first-audio in `en_US-bobby-medium`, clean mid-speech barge-in cancellation, and clear dashboard error when `core_piper` is stopped.
- **Verification:** `tests/test_docs_onboarding.py` passes, zero broken markdown links, and live `jarvis` + StackChan bench check satisfies AE1–AE6.

---

## Verification Contract

| Gate | Command / Check | Covers |
|---|---|---|
| Python unit tests | `venv/bin/pytest tests/ -v` | U1, U2, U3, U4, U5, U6 (AE1–AE3, AE5–AE6) |
| Behaviour tests | `PYTHONPATH=dotty-behaviour venv/bin/pytest dotty-behaviour/tests/ -v` | U5 (AE6) |
| Firmware host tests | `python3 -m unittest firmware/firmware/tests/test_sound_localizer.py firmware/firmware/tests/test_desk_robot_listening.py firmware/firmware/tests/test_listening_lifecycle.py firmware/firmware/tests/test_body_language_listening.py -v` | U5 (R9 / AE6) |
| Lint | `ruff check .` | U1–U5 |
| HAOS mirror parity | `./scripts/sync-haos.sh --check` | U4, U5 (R10 / AE6) |
| Slim image build & size | Local `docker build` of `hassio/dotty/Dockerfile.base` + `Dockerfile`; inspect `docker images` size (<600 MB) and verify `torch`/`scipy`/`fluidsynth` absent | U4 (R5, R11 / AE4) |
| Live HAOS + StackChan bench | Stage `en_US-bobby-medium` to `/share/piper/`, update `5a3f4018_dotty` to `0.2.0` on `jarvis`, check `ha apps stats` (<300 MB), test voice turn + mid-speech barge-in + `purr.opus` + stopped-`core_piper` dashboard alert | U6 (AE1–AE5) |

---

## Definition of Done

| Criterion | Evidence |
|---|---|
| Wyoming TTS (`core-piper:10200`) + ASR (`core-whisper:10300`) are the sole HAOS audio backends with immediate barge-in TCP abort and degraded-state dashboard alerts | U1 tests passing + live `jarvis` bench (AE1, AE2, AE3) |
| ONNX SileroVAD runs without PyTorch; MIDI synthesis and `scipy` removed with `purr.opus` intact | U2 & U3 tests passing + container package audit (AE4, AE5) |
| Single Python 3.12 slim base image published to GHCR and `5a3f4018_dotty` `v0.2.0` running on `jarvis` at `<300 MB` RAM, `<600 MB` base image, `<2 min` incremental update | GHCR build green + `ha apps stats 5a3f4018_dotty` (AE4) |
| Non-HAOS Compose/Pi stacks, deploy/MIDI scripts, legacy providers, and retired standalone docs removed; `sync-haos.sh --check`, `ruff`, `pytest`, and firmware host tests all green | U5 & U6 verification gates green (AE6) |
| All commits carry `Co-Authored-By:` trailer per `CLAUDE.md` | `git log` check |
