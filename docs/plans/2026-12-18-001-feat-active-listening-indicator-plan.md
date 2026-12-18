---
title: Active Listening Indicator and Dual-Mic Localization - Plan
type: feat
date: 2026-12-18
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
---

# Active Listening Indicator and Dual-Mic Localization - Plan

## Goal Capsule

- **Objective:** Give Dotty an unmistakable on-screen active-listening state (perked-up attentive face + directional voice-reactive ear-side sound ripples) paired with a quiet one-shot directional head perk-up on wake, backed by a prerequisite fix to ES7210 dual-mic stereo localization (issue #27).
- **Authority hierarchy:** Product Contract requirements (`R1`–`R11`) own user-visible behavior; Planning Contract decisions (`KTD1`–`KTD8`) own technical mechanisms; Implementation Units (`U1`–`U5`) own sequencing and file scope without amending either.
- **Execution profile:** Firmware C++ changes inside `firmware/` (ESP-IDF v5.5.4, with upstream `xiaozhi-esp32` edits exported to `firmware/firmware/patches/xiaozhi-esp32.patch`) plus a small config default coordination in `dotty-behaviour/` and HAOS mirror sync.
- **Stop conditions:** Stop and surface to the user if bench TDM slot probing on CoreS3 reveals that MIC1 and MIC2 are not independently wired, or that switching AFE to 2-mic `"MM"` mode (`input_reference_ = false`) degrades wake-word barge-in, VAD auto-stop end-pointing, or ASR transcription accuracy on this hardware revision.
- **Tail ownership:** Implementer verifies host C++ unit tests, `dotty-behaviour` pytest suite, HAOS mirror check, ESP-IDF firmware build, and physical bench L/R + desk-angle smoke checks before handoff.

---

## Product Contract

### Summary

Add a firmware-side active-listening state for Dotty across all four desk-robot face skins (`rocky`, `bean`, `blocky`, `visor`). When Dotty catches the wake word and opens the microphone, her eyes perk up into an attentive expression with ear-side sound ripples that gently pulse while waiting and scale continuously with voice loudness, biasing stronger toward the speaker's side. Simultaneously, Dotty performs a subtle one-shot head perk-up toward the approximate speaker direction, holds that pose quietly while the user speaks so servo noise stays out of the microphone, and relaxes smoothly when transitioning to thinking, speaking, or idle. Fixing ES7210 dual-mic channel mapping and `SoundLocalizer` calibration (issue #27) is included as a prerequisite so directional ripples and directional perk-up ship together.

### Problem Frame

From a normal desk viewing angle, Dotty's existing side-ring listening LED (right-ring pixel 11) is hard to see, while her screen remains on the `neutral` face during `LISTENING`. Users cannot tell at a glance whether Dotty caught the wake word, whether the microphone is open, or whether she is actively picking up their voice — unlike the thinking state, which already gives a clear on-screen cue via the 3 periwinkle dots. Separately, `SoundLocalizer` on CoreS3 hardware is currently stuck-left (`balance >= 0.996`, issue #27), which prevents reliable left/right voice awareness for both visual and posture feedback.

### Requirements

**Dual-Mic Localization Prerequisite (Issue #27)**

- R1. Both physical CoreS3 microphones (MIC1 and MIC2) must be captured with matched gain so `SoundLocalizer` produces symmetric balance near `0.0` for centered audio and distinguishable left vs. right balance for off-axis speech.
- R2. Live microphone energy and smoothed left/right balance must be published continuously during `LISTENING` with low latency and zero impact on audio capture stability.

**On-Screen Active-Listening Visuals**

- R3. Across all four desk-robot skins (`rocky`, `bean`, `blocky`, `visor`), entering `LISTENING` must display a perked-up attentive eye expression paired with ear-side sound ripples on both sides of the face.
- R4. While the microphone is open and quiet, the ear-side ripples must show a gentle, unmistakable idle listening pulse; while the user is speaking, the ripples must scale continuously with live voice energy and bias stronger on the side the voice is coming from, falling back to symmetric ripples when direction is centered or ambiguous.
- R5. Ripple energy must apply a noise floor, smoothing, and a brief onset blanking window (~300 ms) so ambient desk hum and the wake popup chime do not trigger false speech-ripple bursts.
- R6. Active-listening visuals must survive the immediate `neutral` emotion applied on `LISTENING` entry, persist across runtime desk-robot skin swaps, and yield immediately when `thinking` (3 dots), any non-neutral `llm` emotion, `SPEAKING`, `STANDBY`, or `sleep` begins — without altering the existing right-ring listening LED contract.

**Physical Head Perk-Up and Quiet-Mic Posture**

- R7. On entering `LISTENING` from idle/wake, Dotty must perform a subtle one-shot head perk-up (slight upward pitch plus small directional yaw toward the speaker's side when direction is clear and no face is already tracked; centered pitch-only perk-up when direction is ambiguous, when a face is already tracked, or when re-entering `LISTENING` directly from `SPEAKING`).
- R8. After the one-shot perk-up completes, Dotty must hold the attentive pose quietly with all background servo motion suppressed (`IdleMotionModifier`, `FaceTrackingModifier` look-at moves, and server-side wake turns) until `LISTENING` ends, preventing servo buzz from bleeding into the microphone.
- R9. When `LISTENING` transitions to `thinking`, `SPEAKING`, `STANDBY`, or `sleep`, Dotty must yield cleanly without cumulative rest-pose drift, relaxing back to her pre-listening rest pose on `STANDBY`/`IDLE`.
- R10. Active-listening visuals and head perk-up must remain completely dormant during privacy `sleep` and yield cooperatively whenever `motion.isModifyLocked()` is held (dance, security sweep, camera capture, sleep), dropping any lock-blocked perk-up that expires rather than firing late mid-speech.
- R11. All head perk-up targets must stay strictly within the safe SCS0009 servo envelope (`yaw -90°..+90°`, `pitch 3°..85°`, `kPitchMin = 30`, `kPitchMax = 850`, respecting `BodyLanguageModifier`'s `12°` working floor).

### Key Flows

- F1. Wake-word turn from desk angle
  - **Trigger:** User says wake word from left, right, or center of Dotty while she is in `STANDBY`.
  - **Steps:** Wake word caches recent stereo direction; device enters `LISTENING`; `DeskRobotAvatar` shows perked-up eyes + idle ear-side ripples (300 ms energy blanking covers popup chime); `BodyLanguageModifier` executes one-shot directional perk-up and holds still; background servo writers stay quiet; as user speaks, ripples expand continuously with speaker-side bias; when `stt` arrives, `thinking` (3 dots + `ponder()`) immediately replaces listening visuals; `SPEAKING` plays response; `STANDBY` relaxes head to pre-listening rest pose.
  - **Covered by:** R1, R2, R3, R4, R5, R6, R7, R8, R9, R11
- F2. Continuous-conversation follow-up turn (`SPEAKING -> LISTENING`)
  - **Trigger:** TTS finishes in auto-stop mode and transitions directly from `SPEAKING` to `LISTENING`.
  - **Steps:** Listening visuals re-engage immediately; head performs a gentle centered pitch-only perk-up (ignoring self-TTS audio direction) while preserving pre-turn rest pose; live ripples track the follow-up utterance.
  - **Covered by:** R3, R4, R5, R7, R9
- F3. Preemption by privacy sleep or motion lock
  - **Trigger:** User triggers sleep mid-listening or walk-up face capture holds `motion.isModifyLocked()` during listening entry.
  - **Steps:** Sleep clears listening visuals, stops body language, and restores normal face-tracking profile so wake does not leave servos stuck quiet; a lock-blocked perk-up expires after ~600 ms instead of firing late mid-speech.
  - **Covered by:** R6, R10

### Acceptance Examples

- AE1. **Covers R1, R4:** Given Dotty is in `LISTENING` with matched dual-mic gain, when the user speaks from the left side of the desk, then the left ear-side ripples expand noticeably stronger than the right ripples; when speaking from dead center, both sides expand symmetrically.
- AE2. **Covers R5, R6:** Given Dotty just entered `LISTENING` and plays the wake popup chime, when the user stays silent, then ripples remain in the gentle idle listening pulse (no false burst from the chime) and survive the immediate `SetEmotion("neutral")` call.
- AE3. **Covers R6, R9:** Given Dotty is showing active-listening ripples in `LISTENING` while holding her perked-up pose, when `stt` arrives and triggers `SetEmotion("thinking")`, then the listening ripples vanish immediately, the 3 periwinkle thinking dots appear cleanly with `ponder()`, and when the turn finishes in `STANDBY`, Dotty returns to her original pre-listening rest pose.
- AE4. **Covers R7, R8, R10:** Given Dotty enters `LISTENING` via wake word with no face tracked, when she finishes her one-shot directional perk-up, then servos emit no further motion commands while the user speaks (neither `IdleMotionModifier`, `FaceTrackingModifier`, nor `dotty-behaviour` `WakeWordTurner` moves the head).
- AE5. **Covers R6, R10:** Given Dotty is mid-`LISTENING` and enters privacy `sleep`, then listening visuals clear immediately, `Sleepy + Zzz` displays cleanly, and after exiting sleep, normal face tracking and idle motion resume.

### Scope Boundaries

**In scope**

- Firmware ES7210 dual-mic gain/channel fix and `SoundLocalizer` live energy/balance telemetry (`firmware/`).
- Active-listening face expression and directional sound ripples across all four `DeskRobotAvatar` skins (`rocky`, `bean`, `blocky`, `visor`).
- One-shot directional head perk-up, quiet-mic servo suppression, and rest-pose preservation in `BodyLanguageModifier` and `FaceTrackingModifier` / `IdleMotionModifier`.
- Default coordination of `WAKE_TURN_ENABLED` in `dotty-behaviour` (plus HAOS mirror sync) so server-side wake turns do not race with firmware perk-up.

**Out of scope**

- Wake-word audio chimes or new sound effects.
- Changes to the existing 3-dot thinking animation or right-ring LED pixel contract.
- Continuous mid-sentence head tracking while the microphone is recording.
- Legacy `default` StackChan face skin (`DefaultAvatar`).
- Dashboard UI or server-side perception-bus redesign.

#### Deferred to Follow-Up Work

- **Hardware 3-channel/4-channel TDM AEC (`MMR` / `MMNR`)**: If bench probing reveals MIC3 carries an AW88298 speaker loopback and hardware device AEC is desired alongside dual-mic stereo in the future, upgrading `audio_service.cc` and `cores3_audio_codec.cc` to 3/4-slot TDM with L/R de-interleaving is deferred to a dedicated follow-up.
- **Re-enabling `dotty-behaviour` `SOUND_TURN_ENABLED` during idle**: Once issue #27 is verified on bench, flipping `SOUND_TURN_ENABLED` for idle ambient sound turns is a separate behavioral tuning decision outside active listening.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Configure ES7210 for matched 2-mic stereo (`input_channels_=2`, `input_reference_=false`, AFE `"MM"`)** *(session-settled: user-directed — chosen over deferring issue #27 and shipping symmetric-only now: enables real left/right voice localization so directional ripples and directional perk-up ship together; governs R1, R2)*. Research confirmed `CONFIG_USE_DEVICE_AEC` is already disabled in `sdkconfig`, CoreS3's two physical MEMS mics are MIC1 (slot 0) and MIC2 (slot 1), and the stuck-left bug stems from `cores3_audio_codec.cc` leaving channel 1 at 0 dB while setting channel 0 to 30 dB and mislabeling channel 1 as AEC ref (`MR`). Applying `input_gain_` to `ESP_CODEC_DEV_MAKE_CHANNEL_MASK(0) | ESP_CODEC_DEV_MAKE_CHANNEL_MASK(1)` and unconditionally masking both channels in `EnableInput()` fixes issue #27 without 4-slot TDM re-plumbing. A mandatory bench RMS probe in `U1` verifies physical L/R polarity and checks MIC3 before committing the final channel mask.
- KTD2. **Publish live voice energy and balance via lock-free `std::atomic<float>` on `SoundLocalizer`** *(governs R2, R4, R5)*. `AudioInputTask` runs on Core 0 at 100 Hz while `_stackchan_update_task` / LVGL runs on Core 1 at ~30 FPS. Storing smoothed EMA energy and smoothed L/R balance in relaxed `std::atomic<float>` fields on `SoundLocalizer::Instance()` eliminates mutex contention, heap allocation, and LVGL lock risk, and survives runtime avatar skin swaps automatically.
- KTD3. **Model active listening as an orthogonal flag + flourish (`DESK_FX_LISTEN`) on `DeskRobotAvatar`** *(session-settled: user-directed — chosen over corner equalizer, full-screen border glow, and lower-face ribbon; governs R3, R4, R5, R6)*. Because `application.cc` calls `SetStatus(LISTENING)` immediately followed by `SetEmotion("neutral")`, and later calls `SetEmotion("thinking")` while still in `LISTENING`, an orthogonal `setListening(bool)` state on `DeskRobotAvatar` (coordinated by `StackChanAvatarDisplay`) lets `"neutral"` preserve active-listening visuals while `"thinking"`, non-neutral `llm` emotions, `SPEAKING`, `STANDBY`, and `sleep` clear them cleanly. Ear-side arcs anchor to `left_outer` / `right_outer` inside `drawFlourishes()`, with `_gaze_x` gently centered and coordinates clamped to `[0, kLogicalW - 1]` so `blocky`'s 18 logical px margin and `visor`'s cyclops bar never clip.
- KTD4. **Extend `BodyLanguageModifier` with `listen(dyaw_deg, dpitch_deg)` (`Phase::ListenMove` -> `Phase::ListenHold`)** *(session-settled: user-directed — chosen over screen-only or wake chime; governs R7, R8, R9, R10, R11)*. Mirrors the existing `ponder()` pattern: moves once to a subtle attentive offset (e.g., `+6°` pitch, `±12°` yaw when directional), holds completely still with zero sway, preserves pre-listening `_rest_angles` even if `ponder()` or `speaking()` follows directly, and expires `ListenMove` after ~600 ms if `motion.isModifyLocked()` blocks it (e.g., walk-up face capture guard) so it never fires late mid-speech.
- KTD5. **Suppress background servo motion during `LISTENING` via `ChatProfile::suppress_servo_motion`** *(governs R8, R10)*. Setting `suppress_servo_motion = true` on `kChatProfileListening` gates only `_maybeIssueLookAt()` in `FaceTrackingModifier` and servo ticks in `IdleMotionModifier`, keeping face presence detection (`face_detected`/`face_lost`) and `_capture_guard_held` release intact. On exiting `LISTENING` (`suppress_servo_motion` transitioning `true -> false`), `IdleMotionModifier` resets `_next_tick` forward by a full interval and `FaceTrackingModifier` re-seeds `_last_cmd` / engages `_post_release_throttle` so resuming face tracking does not snap at full speed.
- KTD6. **Cache wake-word direction on `SoundLocalizer` and arm onset blanking after playback drain + popup chime** *(governs R5, R7)*. Storing `CacheWakeDirection()` / `ConsumeWakeDirection(ttl_us)` on `SoundLocalizer` (invoked from `Application::HandleWakeWordDetectedEvent()`) keeps upstream `application.h` untouched while preventing `CONNECTING` latency (>1 s) from aging out wake direction. Transitioning `SPEAKING -> LISTENING` skips cached wake yaw (using centered pitch-only perk-up) so Dotty never perks up toward her own TTS tail, and a `ResetListeningBlanking(300)` hook invoked immediately after `WaitForPlaybackQueueEmpty()` and `PlaySound(OGG_POPUP)` guarantees the 300 ms blanking window covers actual chime and post-TTS decay.
- KTD7. **Flip `dotty-behaviour` `WAKE_TURN_ENABLED` default to `0`** *(governs R8)*. `WakeWordTurner` currently defaults to `1` and sends asynchronous MCP `set_head_angles(±45°)` commands ~200–500 ms after wake, bypassing `motion.isModifyLocked()` and racing with firmware `body->listen()` mid-speech. Defaulting `WAKE_TURN_ENABLED` to `0` (and auditing deployed `.env` files so it is not pinned to `1`) gives firmware clean ownership of pre-speech wake turns while retaining the env override for operators who explicitly want server-side turns.
- KTD8. **Use host-side C++ unit tests mirroring `firmware/firmware/tests/test_voice_speaking_state.py`** *(verification strategy)*. Extracting real C++ methods with lightweight platform stubs and compiling with `g++ -std=c++17` validates `SoundLocalizer` math, `DeskRobotAvatar` ripple bounds/state transitions, and `BodyLanguageModifier` phase transitions in seconds without ESP-IDF hardware, complemented by ESP-IDF Docker build and physical L/R bench UAT.

### High-Level Technical Design

#### Component & Audio-to-Display Data Flow

```mermaid
flowchart TB
  MIC["ES7210 Dual-Mic (MIC1 + MIC2, matched gain)"] -->|"100 Hz stereo PCM (Core 0)"| AS["AudioService::OnStereoFrame"]
  AS --> SL["SoundLocalizer (HPF energy, IID balance, DirSummary)"]
  SL -->|"std::atomic<float> energy + balance (lock-free)"| DRA["DeskRobotAvatar (~30 FPS LVGL, Core 1)"]
  SL -->|"cached DirSummary on wake"| APP["Application (xiaozhi-esp32)"]
  APP -->|"SetStatus / SetEmotion / wake re-arm"| DISP["StackChanAvatarDisplay"]
  DISP -->|"setListening(bool) + 300ms blanking"| DRA
  DISP -->|"body->listen(dyaw, dpitch) / ponder / quiet"| BL["BodyLanguageModifier"]
  DISP -->|"kChatProfileListening (suppress_servo_motion=true)"| FT["FaceTrackingModifier + IdleMotionModifier"]
  SM["StateManager (onEnterSleep)"] -->|"clear listening + body->stop() + restore profile"| DISP
```

#### Listening Visual & Posture State Lifecycle

```mermaid
stateDiagram-v2
  [*] --> Standby: idle / neutral
  Standby --> ListeningActive: SetStatus(LISTENING)\n[perked eyes + ripples + 300ms blanking\n+ one-shot ListenMove -> ListenHold\n+ suppress_servo_motion=true]
  ListeningActive --> ListeningActive: SetEmotion("neutral")\n(stays active)
  ListeningActive --> ThinkingOverlap: stt -> SetEmotion("thinking")\n[clear ripples, show 3 dots,\nbody->ponder() preserves rest pose,\nred LED stays on]
  ThinkingOverlap --> ListeningActive: barge-in wake word\n(re-arm listening visuals)
  ThinkingOverlap --> Speaking: tts sentence_start\n[body->speaking()]
  ListeningActive --> Speaking: direct tts sentence_start
  Speaking --> ListeningActive: tts stop (AutoStop)\n[centered pitch-only perk-up]
  Speaking --> Standby: tts stop (ManualStop)\n[body->quiet() -> ReturnRest]
  ListeningActive --> Standby: SetStatus(STANDBY)\n[clear ripples + body->quiet() -> ReturnRest]
  ListeningActive --> PrivacySleep: StateManager::onEnterSleep\n[clear ripples + body->stop()\n+ restore profile + Sleepy Zzz]
  PrivacySleep --> Standby: onExitSleep
```

### System-Wide Impact

- **Firmware submodule & upstream patch hygiene:** Edits under `firmware/firmware/xiaozhi-esp32/` (`application.cc`, `audio_service.cc`, `afe_wake_word.cc` if touched) MUST be exported to `firmware/firmware/patches/xiaozhi-esp32.patch` so `fetch_repos.py` applies cleanly on fresh builds. Adding any new `.cpp/.h` under `main/stackchan/` requires `touch main/CMakeLists.txt` or `idf.py reconfigure`.
- **Server-side perception consumers (`dotty-behaviour`):** Fixing issue #27 makes `sound_event` and `wake_word_detected` directions accurate for the first time. Defaulting `WAKE_TURN_ENABLED=0` prevents server-side MCP turns from colliding with firmware perk-up during speech; `SOUND_TURN_ENABLED` already defaults to `0` and remains idle-only.
- **HAOS App mirror parity:** Editing `dotty-behaviour/config.py` requires running `scripts/sync-haos.sh` and verifying with `scripts/sync-haos.sh --check` so `hassio/dotty/app/` stays in sync.
- **Documentation:** Update `docs/desk-robot-skin.md` (document the active-listening flourish/expression) and `docs/modes.md` (note that `listening` now pairs face/posture feedback with the unchanged right-ring pixel 11 LED).

### Risks and Dependencies

| Risk | Severity | Mitigation |
|---|---|---|
| CoreS3 MIC1/MIC2 physical L/R polarity inverted vs. slot 0/1 | Medium | Run quick bench RMS + clap L/R diagnostic in `U1` to confirm sign before locking balance polarity. |
| Disabling `input_reference_` changes `AfeWakeWord` behavior when speaker is playing (barge-in) | Medium | Note `CONFIG_USE_DEVICE_AEC` is already off in `sdkconfig` and ch1 was previously 0 dB MIC2, not real AEC ref; verify wake-word detection during playback on bench in `U1`. |
| `OGG_POPUP` or room fan causes false speech ripples | Low | Apply 300 ms onset blanking (`KTD6`) plus tunable noise floor and EMA smoothing in `SoundLocalizer` (`U1`/`U2`). |
| `WakeWordTurner` in deployed `dotty-behaviour` container fights firmware perk-up | Medium | Default `WAKE_TURN_ENABLED=0` in `U5` and document env override. |
| `blocky` skin (18 logical px margin) clips ear-side ripples under gaze/sway | Low | Dampen/center `_gaze_x` during active listening and clamp all ripple pixels to `[0, kLogicalW - 1]` (`U2`). |

### Sources and Research

- `firmware/firmware/main/hal/board/cores3_audio_codec.cc` (`EnableInput`, `CreateDuplexChannels`, ES7210 gain/channel mask)
- `firmware/firmware/main/hal/board/config.h` (`AUDIO_INPUT_REFERENCE`, `DISPLAY_WIDTH`, `DISPLAY_HEIGHT`)
- `firmware/firmware/main/stackchan/sound_localizer.h` and `firmware/firmware/main/stackchan/sound_localizer.cpp`
- `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.h` and `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.cpp`
- `firmware/firmware/main/hal/board/stackchan_display.h` and `firmware/firmware/main/hal/board/stackchan_display.cc`
- `firmware/firmware/main/stackchan/modifiers/body_language.h` and `firmware/firmware/main/stackchan/modifiers/body_language.cpp`
- `firmware/firmware/main/stackchan/modifiers/face_tracking.h` and `firmware/firmware/main/stackchan/modifiers/face_tracking.cpp`
- `firmware/firmware/main/stackchan/modifiers/idle_motion.h`
- `firmware/firmware/main/stackchan/modes/state_manager.cpp` (`onEnterSleep`, right-ring pixel 11)
- `firmware/firmware/xiaozhi-esp32/main/application.cc` (`HandleWakeWordDetectedEvent`, `HandleStateChangedEvent`, `stt`/`llm`/`tts` handlers)
- `firmware/firmware/tests/test_voice_speaking_state.py` (host C++ unit test harness pattern)
- `dotty-behaviour/config.py` and `dotty-behaviour/consumers/wake_word_turner.py`
- `docs/desk-robot-skin.md`, `docs/modes.md`, `docs/hardware.md`, `docs/uat-runbook.md`

---

## Implementation Units

### U1. ES7210 Dual-Mic Fix, Stereo Localizer Calibration, and Lock-Free Audio Telemetry

- **Goal:** Fix issue #27 so both CoreS3 MEMS microphones capture with matched gain for true stereo localization, and expose lock-free live voice energy and L/R balance from `SoundLocalizer` for the display task.
- **Requirements:** R1, R2
- **Dependencies:** None
- **Files:**
  - Modify: `firmware/firmware/main/hal/board/config.h`
  - Modify: `firmware/firmware/main/hal/board/cores3_audio_codec.cc`
  - Modify: `firmware/firmware/main/stackchan/sound_localizer.h`
  - Modify: `firmware/firmware/main/stackchan/sound_localizer.cpp`
  - Test: `firmware/firmware/tests/test_sound_localizer.py` (new, following `test_voice_speaking_state.py`)
- **Approach:**
  1. In `config.h` and `cores3_audio_codec.cc`, apply `KTD1`: configure 2-mic stereo (`input_channels_ = 2`, `input_reference_ = false`), unconditionally enable `ESP_CODEC_DEV_MAKE_CHANNEL_MASK(0) | ESP_CODEC_DEV_MAKE_CHANNEL_MASK(1)` in `EnableInput()`, and apply `input_gain_` to both channels so MIC1 and MIC2 are gain-matched.
  2. In `sound_localizer.{h,cpp}`, evaluate `kEnergyThreshold` against mean channel energy `(left_energy + right_energy) / 2` (so raising MIC2 from 0 dB to +30 dB does not double summed energy and flood WebSocket `sound_event` during ambient conversation), and add relaxed `std::atomic<float>` live telemetry (`live_energy` normalized `[0.0, 1.0]` with noise floor + fast-attack / medium-decay EMA, and `live_balance` in `[-1.0, +1.0]` smoothed toward `0.0` when below threshold) updated inside `OnStereoFrame()`, per `KTD2`.
  3. Add a `GetLiveLevel()` accessor returning `{energy, balance}` lock-free for Core 1 consumers, add `CacheWakeDirection(const DirSummary&)` / `ConsumeWakeDirection(int64_t ttl_us)` on `SoundLocalizer` (`KTD6`), and ensure channel polarity matches physical left/right once verified on bench (no `%lld` format specifiers in any new ESP-IDF logs).
- **Execution note:** Before finalizing polarity, verify physical MIC1/MIC2 L/R mapping and MIC3 status with a quick bench RMS log during a left/center/right clap test, and verify wake-word barge-in during TTS playback, VAD auto-stop end-pointing, and ASR transcription accuracy under `"MM"` mode.
- **Patterns to follow:** `firmware/firmware/main/stackchan/sound_localizer.cpp` (HPF + energy/IID calculation), `firmware/firmware/tests/test_voice_speaking_state.py` (host `g++ -std=c++17` extraction test).
- **Test scenarios:**
  - **Happy path (Covers AE1):** Feeding synthetic stereo PCM with equal L/R amplitude produces `live_balance` near `0.0` (`|balance| < 0.05`) and `GetRecentDirection()` returns `"centre"`; feeding stronger left or right channel produces corresponding positive/negative `live_balance` (matching `SoundLocalizer`'s `(left - right) / total` convention) and `"left"`/`"right"` direction.
  - **Matched-gain threshold stability:** Feeding matched dual-mic ambient conversation frames whose per-channel energy is below the single-mic threshold (e.g., 700M per channel, 1.4B summed) stays below `kEnergyThreshold` and does not emit `sound_event`.
  - **Noise floor & smoothing:** Feeding low-level background noise below the noise floor keeps `live_energy` at `0.0` and `live_balance` relaxed toward `0.0`; a sudden speech burst ramps `live_energy` up rapidly and decays smoothly after speech stops.
  - **Edge cases:** Zero-length or all-zero PCM frames do not produce `NaN`/`Inf` in `live_energy` or `live_balance`; extreme clipping amplitudes clamp cleanly to `[0.0, 1.0]` and `[-1.0, +1.0]`.
  - **Integration scenario:** `cores3_audio_codec.cc` configures `fs.channel_mask` with both `BIT(0)` and `BIT(1)` and sets gain on both channels regardless of `input_reference_` state.
- **Verification:** `test_sound_localizer.py` passes with host `g++`; ESP-IDF build succeeds; bench clap + voice test confirms L/C/R `SoundLocalizer` output is balanced and `"MM"` mode preserves wake-word barge-in, VAD auto-stop, and ASR transcription quality.

### U2. DeskRobotAvatar Active-Listening Expression and Directional Sound Ripples

- **Goal:** Render a perked-up attentive eye state and directional voice-reactive ear-side sound ripples across all four `DeskRobotAvatar` skins (`rocky`, `bean`, `blocky`, `visor`).
- **Requirements:** R3, R4, R5, R6
- **Dependencies:** U1
- **Files:**
  - Modify: `firmware/firmware/main/stackchan/avatar/avatar/avatar.h`
  - Modify: `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.h`
  - Modify: `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.cpp`
  - Test: `firmware/firmware/tests/test_desk_robot_listening.py` (new)
- **Approach:**
  1. Add a virtual no-op `setListening(bool active, uint32_t blank_ms = 300) {}` on the `Avatar` base class in `avatar.h` (so `DefaultAvatar` degrades cleanly without dynamic casts), and override it in `DeskRobotAvatar` with `isListening()` plus a `DESK_FX_LISTEN` bit (using an unused bit in `uint16_t`), per `KTD3`.
  2. In `DeskRobotAvatar::setDeskEmotion(e)`, clear `_listening = false` whenever `e != DeskEmotion::Neutral` (guarding direct `Avatar::setEmotion()` callers such as `StateManager::onEnterSecurity()`), gate listening rendering on `_desk_emotion == DeskEmotion::Neutral && !_asleep`, and suppress random Neutral `_squint` triggers while `_listening` is active.
  3. When `_listening` is active on a neutral face: subtly lift and slightly widen eyes (perked-up attentive look) and gently dampen/center `_gaze_x` so ear-side margins stay balanced across all 4 skins.
  4. Add a compact arc/ripple drawing helper in `desk_robot.cpp` invoked from `drawFlourishes(left_outer, right_outer, eye_top, eye_bottom, t)`: read `SoundLocalizer::Instance().GetLiveLevel()` (clamped to `0.0` during the onset `blank_ms` window, per `KTD6`), draw 1 gently breathing arc per side while quiet, and expand up to 3 arcs with brightness/radius scaled by `energy` and left/right bias scaled by `balance` (symmetric when `|balance|` is small).
  5. Clamp all ripple coordinates strictly within `[0, kLogicalW - 1]` and `[0, kLogicalH - 1]` so `blocky` (18 logical px margin) and `visor` (cyclops bar) render cleanly without clipping or artifacts.
- **Patterns to follow:** `DESK_FX_DOTS` and `drawFlourishes()` in `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.cpp`.
- **Test scenarios:**
  - **Happy path (Covers AE1, AE2):** When `setListening(true, 300)` is active after the 300 ms blanking window, quiet audio (`energy = 0`) draws 1 idle arc per side; loud left-biased audio (`energy = 0.8, balance = +0.6`) draws more/larger arcs on the left side than the right; centered audio (`balance = 0.0`) draws symmetric arcs on both sides.
  - **Onset blanking (Covers AE2):** During the first 300 ms after `setListening(true, 300)`, high audio energy (`energy = 1.0`, simulating `OGG_POPUP`) is suppressed to idle-pulse arcs only.
  - **All 4 skins bounds check:** Stepping and rendering listening flourishes on `rocky`, `bean`, `blocky`, and `visor` (including worst-case sway/gaze offsets) keeps every drawn pixel within `[0, 127]` × `[0, 79]` with zero out-of-bounds writes.
  - **Non-neutral guard & squint suppression:** Direct `setEmotion(Emotion::Angry)` clears `_listening` immediately so ripples never render over non-neutral faces; stepping `stepAnimation()` over 20 s while `_listening` is active triggers zero Neutral squints.
  - **State yield:** Calling `setListening(false)` immediately stops listening eye lift and ripples on the next frame without disturbing `DESK_FX_DOTS` (thinking dots).
- **Verification:** `test_desk_robot_listening.py` passes with host `g++`; visual inspection on StackChan hardware confirms clear desk-angle legibility across `rocky`, `bean`, `blocky`, and `visor`.

### U3. StackChanAvatarDisplay Listening Lifecycle and Sleep/Skin Sync

- **Goal:** Wire active-listening visual activation, yielding, onset blanking, skin-swap preservation, and sleep preemption cleanly across `Application`, `StackChanAvatarDisplay`, and `StateManager`.
- **Requirements:** R2, R5, R6, R10
- **Dependencies:** U1, U2
- **Files:**
  - Modify: `firmware/firmware/xiaozhi-esp32/main/display/display.h`
  - Modify: `firmware/firmware/main/hal/board/stackchan_display.h`
  - Modify: `firmware/firmware/main/hal/board/stackchan_display.cc`
  - Modify: `firmware/firmware/main/stackchan/modes/state_manager.cpp`
  - Modify: `firmware/firmware/xiaozhi-esp32/main/application.cc`
  - Modify: `firmware/firmware/patches/xiaozhi-esp32.patch`
  - Test: `firmware/firmware/tests/test_listening_lifecycle.py` (new)
- **Approach:**
  1. Move `AudioService::OnStereoFrame` -> `SoundLocalizer::Instance().OnStereoFrame` registration from lazy `STANDBY` into `StackChanAvatarDisplay::SetupUI()` so stereo telemetry is active from boot.
  2. Add virtual no-op hooks `RearmListening(uint32_t blank_ms = 300)` and `ResetListeningBlanking(uint32_t blank_ms = 300)` on `Display` (`display.h`), overridden by `StackChanAvatarDisplay`. In `application.cc`, call `display->ResetListeningBlanking(300)` immediately after `WaitForPlaybackQueueEmpty()` and `PlaySound(OGG_POPUP)` in `kDeviceStateListening` (`KTD6`), and call `display->RearmListening(300)` on barge-in wake word while already in `kDeviceStateListening` (restoring `listening_visual_active_ = true`, calling `setListening(true, 300)`, and re-engaging `body->listen()` in `U4`). Export all `xiaozhi-esp32/` diffs to `firmware/firmware/patches/xiaozhi-esp32.patch`.
  3. In `stackchan_display.cc`: track `listening_visual_active_` separately from `in_listening_status_` (which owns the red LED); enable `avatar.setListening(true, 300)` on `SetStatus(LISTENING)`; keep it active on `SetEmotion("neutral")` when `listening_visual_active_` is true; immediately clear it (`setListening(false)`) on `SetEmotion("thinking")`, any non-neutral `llm` emotion, `SetStatus(SPEAKING)`, `SetStatus(STANDBY)`, and `SetEmotion("sleepy")`.
  4. In `SetAvatarSkin()`, re-apply `setListening(true, 0)` on the newly created `Avatar` when `listening_visual_active_` is true (virtual no-op for `default`).
  5. Add a sleep-preemption hook called by `StateManager::onEnterSleep()` that clears `in_listening_status_` and `listening_visual_active_`, calls `avatar.setListening(false)`, stops `BodyLanguageModifier`, and restores the non-listening `FaceTrackingModifier` profile so exiting sleep never leaves servos stuck quiet.
- **Patterns to follow:** `in_listening_status_` and `SetAvatarSkin()` in `firmware/firmware/main/hal/board/stackchan_display.cc`; `StateManager::onEnterSleep()` in `firmware/firmware/main/stackchan/modes/state_manager.cpp`.
- **Test scenarios:**
  - **Happy path (Covers AE2, AE3):** `SetStatus(LISTENING)` followed immediately by `SetEmotion("neutral")` keeps listening visuals active; subsequent `SetEmotion("thinking")` clears listening visuals while keeping the right-ring listening pixel lit.
  - **Post-drain onset blanking (Covers AE2):** Calling `ResetListeningBlanking(300)` after a simulated 400 ms `WaitForPlaybackQueueEmpty()` + `PlaySound(OGG_POPUP)` refreshes the 300 ms blanking window so chime audio does not trigger false ripples.
  - **LLM & speaking transitions:** Non-neutral `SetEmotion("happy")` (pre-TTS `llm` frame), `SetStatus(SPEAKING)`, and `SetStatus(STANDBY)` all clear listening visuals immediately.
  - **Barge-in re-arm:** Calling `RearmListening(300)` during `LISTENING` after `SetEmotion("thinking")` restores `listening_visual_active_`, re-arms the 300 ms blanking window, and re-enables ripples.
  - **Skin swap mid-listening:** Switching `rocky` -> `visor` while `listening_visual_active_` is true re-enables listening visuals on the new `DeskRobotAvatar`; switching to `default` degrades cleanly via the virtual no-op without crashing.
  - **Sleep preemption (Covers AE5):** Entering privacy sleep mid-`LISTENING` clears listening visuals, stops body language, and restores the default chat profile so wake-from-sleep resumes normal tracking.
- **Verification:** `test_listening_lifecycle.py` passes with host `g++`; `git -C firmware/firmware/xiaozhi-esp32 diff HEAD` matches `firmware/firmware/patches/xiaozhi-esp32.patch` cleanly.

### U4. BodyLanguageModifier One-Shot Directional Perk-Up, Wake Direction Cache, and Listening Servo Quietness

- **Goal:** Add a quiet one-shot directional head perk-up on `LISTENING` entry backed by a wake-word direction cache, preserve pre-listening rest pose, and suppress background servo motion (`FaceTrackingModifier` look-at and `IdleMotionModifier`) while listening.
- **Requirements:** R7, R8, R9, R10, R11
- **Dependencies:** U3
- **Files:**
  - Modify: `firmware/firmware/main/stackchan/modifiers/body_language.h`
  - Modify: `firmware/firmware/main/stackchan/modifiers/body_language.cpp`
  - Modify: `firmware/firmware/main/stackchan/modifiers/face_tracking.h`
  - Modify: `firmware/firmware/main/stackchan/modifiers/face_tracking.cpp`
  - Modify: `firmware/firmware/main/stackchan/modifiers/idle_motion.h`
  - Modify: `firmware/firmware/main/hal/board/stackchan_display.cc`
  - Modify: `firmware/firmware/xiaozhi-esp32/main/application.cc`
  - Modify: `firmware/firmware/patches/xiaozhi-esp32.patch`
  - Test: `firmware/firmware/tests/test_body_language_listening.py` (new)
- **Approach:**
  1. In `application.cc` (`HandleWakeWordDetectedEvent`), store the wake-word `DirSummary` via `SoundLocalizer::Instance().CacheWakeDirection(dir)` (`KTD6`, keeping upstream `application.h` untouched) so `CONNECTING` latency does not lose speaker direction before `SetStatus(LISTENING)` runs, and export the updated diff to `firmware/firmware/patches/xiaozhi-esp32.patch`.
  2. In `body_language.{h,cpp}`, add `Phase::ListenMove` and `Phase::ListenHold` plus `listen(float dyaw_deg, float dpitch_deg)` per `KTD4`: explicitly set `_talking = false` (mirroring `quiet()`), capture `_rest_angles` only if `!_has_rest`, issue one `moveOffset()` clamped strictly to safe SCS0009 limits (`R11`: `kPitchMin = 30`, `kPitchMax = 850`), then hold still in `ListenHold` (zero sway). Add a ~600 ms deadline on `ListenMove` so a move blocked by `motion.isModifyLocked()` is dropped cleanly rather than firing late mid-speech.
  3. Guard `ponder()` (currently resets `_has_rest = false`) so transitioning `ListenMove`/`ListenHold` -> `ponder()` preserves the original pre-listening `_rest_angles`, preventing cumulative drift across turns.
  4. In `face_tracking.h`, `face_tracking.cpp`, and `idle_motion.h`, add `bool isTracking() const` (`_state != State::Idle`) on `FaceTrackingModifier` and `bool suppress_servo_motion` on `ChatProfile` (`true` on `kChatProfileListening`, `false` elsewhere) per `KTD5`: gate `_maybeIssueLookAt()` in `FaceTrackingModifier`, add `setServoSuppressed(bool)` on `IdleMotionModifier` forwarded from `FaceTrackingModifier::setChatProfile()`, keep `face_detected`/`face_lost` and `_capture_guard_held` release intact, and on `suppress_servo_motion` transitioning `true -> false`, reset `IdleMotionModifier`'s `_next_tick` forward and re-seed `_last_cmd` / engage `_post_release_throttle` in `FaceTrackingModifier` to prevent a full-speed post-listening head snap.
  5. In `stackchan_display.cc` (`SetStatus(LISTENING)` and `RearmListening()`): replace `body->quiet()` with `body->listen(dyaw, dpitch)` where `dpitch` is a subtle upward perk (e.g., `+6°`) and `dyaw` is `±12°` from `SoundLocalizer::Instance().ConsumeWakeDirection(ttl_us)` ONLY when entering from non-`SPEAKING`, direction is non-centre, and `!face_tracking->isTracking()`; otherwise `dyaw = 0` (centered pitch-only perk-up).
- **Patterns to follow:** `BodyLanguageModifier::ponder()` and `ReturnRest` in `firmware/firmware/main/stackchan/modifiers/body_language.cpp`; `kChatProfileListening`, `setChatProfile()`, and `_post_release_throttle` in `firmware/firmware/main/stackchan/modifiers/face_tracking.{h,cpp}`.
- **Test scenarios:**
  - **Happy path (Covers AE4):** `body->listen(-12.0f, 6.0f)` moves once to clamped `(rest_yaw - 12°, rest_pitch + 6°)` and enters `ListenHold`; subsequent ticks issue zero servo moves.
  - **Rest-pose & `_talking` preservation (Covers AE3):** Sequence `speaking() -> listen(0, 6) -> ponder() -> quiet()` clears `_talking` so `ponder()` enters `PonderDelay` (and `feel(Happy)` does not trigger a speaking gesture), then returns to the original pre-listening `_rest_angles`, not the perked pose.
  - **Wake direction cache & continuous turn (`SPEAKING -> LISTENING`):** A cached wake direction taken before a 1.2 s `CONNECTING` delay is consumed on `LISTENING` entry; stale directions older than TTL (e.g., 3 s) or transitions from `SPEAKING -> LISTENING` fall back to centered `listen(0, 6)` without yaw.
  - **Motion-lock expiry (Covers AE4):** When `motion.isModifyLocked()` is true for >600 ms after `listen()` is called, `ListenMove` expires cleanly without issuing a delayed servo command once the lock releases.
  - **Servo limit clamping:** Extreme offsets clamp within `yaw [-90°, +90°]` and `pitch [3°, 85°]` (`kPitchMin = 30`, `kPitchMax = 850`, respecting `12°` working floor).
  - **Background servo suppression & damped resume (Covers AE4):** With `kChatProfileListening` active (`suppress_servo_motion = true`), `FaceTrackingModifier` continues emitting face presence transitions while issuing zero `lookAtNormalized` calls, and `IdleMotionModifier` issues zero idle moves; on exiting `LISTENING` (`true -> false`), `FaceTrackingModifier` re-seeds `_last_cmd` / engages `_post_release_throttle` so it does not fire an immediate full-speed head snap.
- **Verification:** `test_body_language_listening.py` passes with host `g++`; bench observation confirms single crisp perk-up on wake, silent servos during speech, and smooth return to rest on `STANDBY`.

### U5. Coordinate `dotty-behaviour` `WakeWordTurner` Default, Sync HAOS Mirror, and Update Docs

- **Goal:** Prevent `dotty-behaviour`'s server-side `WakeWordTurner` from racing with firmware perk-up by defaulting `WAKE_TURN_ENABLED` to `0`, sync the HAOS App mirror, and document the new listening behavior.
- **Requirements:** R8
- **Dependencies:** U4
- **Files:**
  - Modify: `dotty-behaviour/config.py`
  - Create: `dotty-behaviour/tests/test_wake_turner_gate.py`
  - Modify: `docs/desk-robot-skin.md`
  - Modify: `docs/modes.md`
  - Modify: `docs/uat-runbook.md`
  - Synced mirror: `hassio/dotty/app/` (via `scripts/sync-haos.sh`)
- **Approach:**
  1. In `dotty-behaviour/config.py`, change `WAKE_TURN_ENABLED` default from `"1"` to `"0"` (`KTD7`) with a concise comment noting that firmware `BodyLanguageModifier::listen()` now owns pre-speech directional perk-up and setting `WAKE_TURN_ENABLED=1` re-enables server-side MCP turns if desired. Note in rollout/docs that operators should audit deployed `.env` files to ensure `WAKE_TURN_ENABLED` is not pinned to `1`.
  2. Add `dotty-behaviour/tests/test_wake_turner_gate.py` (mirroring `test_sound_turner_gate.py`) to verify `config.WAKE_TURN_ENABLED` defaults to `False` when unset and `True` when `WAKE_TURN_ENABLED=1`.
  3. Run `scripts/sync-haos.sh` so `hassio/dotty/app/` matches `dotty-behaviour/`.
  4. Update `docs/desk-robot-skin.md`, `docs/modes.md`, and `docs/uat-runbook.md` (UP5) to document the active-listening face expression, directional sound ripples, and firmware-owned quiet-mic perk-up alongside the unchanged pixel 11 LED.
- **Patterns to follow:** `SOUND_TURN_ENABLED` default handling in `dotty-behaviour/config.py` and `dotty-behaviour/tests/test_sound_turner_gate.py`.
- **Test scenarios:**
  - **Default disabled (Covers AE4):** Reloading `dotty-behaviour/config.py` with `WAKE_TURN_ENABLED` unset in env yields `WAKE_TURN_ENABLED is False`.
  - **Explicit opt-in preserved:** Reloading `dotty-behaviour/config.py` with `WAKE_TURN_ENABLED=1` yields `WAKE_TURN_ENABLED is True`.
- **Verification:** `dotty-behaviour` pytest suite passes; `scripts/sync-haos.sh --check` exits 0 with zero drift.

---

## Verification Contract

| Gate | Command / Method | Covers |
|---|---|---|
| Host C++ unit tests (existing + new) | `python3 -m unittest discover -s firmware/firmware/tests -p 'test_*.py'` | U1, U2, U3, U4 |
| `dotty-behaviour` test suite | `pytest dotty-behaviour/tests/` | U5 |
| HAOS mirror parity check | `scripts/sync-haos.sh --check` | U5 |
| Upstream patch hygiene check | `git -C firmware/firmware/xiaozhi-esp32 diff HEAD` matches `firmware/firmware/patches/xiaozhi-esp32.patch` | U3 |
| ESP-IDF firmware build | `docker run --rm -v "$PWD/firmware/firmware:/project" -w /project espressif/idf:v5.5.4 bash -lc 'git config --global --add safe.directory "*" && python fetch_repos.py && idf.py build'` | U1–U4 |
| Physical bench UAT (L/R spatial + desk angle + `"MM"` AFE) | Flash via USB-C; run L/C/R clap + speech test (verifying `SoundLocalizer` balance, directional ripples across all 4 skins, one-shot perk-up + silent servos during speech, `thinking` 3-dot yield, sleep preemption, wake-word barge-in during TTS playback, VAD auto-stop end-pointing, and ASR transcription accuracy under `"MM"` mode) | R1–R11, AE1–AE5 |

---

## Definition of Done

- All five implementation units (`U1`–`U5`) are complete and verified against their test scenarios.
- All automated gates in the Verification Contract pass (host C++ tests, `dotty-behaviour` pytest, `scripts/sync-haos.sh --check`, and ESP-IDF `idf.py build`).
- Upstream `xiaozhi-esp32` changes are cleanly captured in `firmware/firmware/patches/xiaozhi-esp32.patch` and apply cleanly on a fresh `fetch_repos.py` run.
- Physical bench verification confirms issue #27 is resolved (left/center/right localization works), active-listening visuals are legible from a desk angle across `rocky`, `bean`, `blocky`, and `visor`, and servos remain quiet during speech.
- Any temporary diagnostic logs, bench probes, or abandoned experimental code from implementation are cleaned up before completion.
