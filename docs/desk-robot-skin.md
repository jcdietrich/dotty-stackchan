# DeskRobotAvatar Skin & BodyLanguageModifier

Optional, runtime-swappable facial expression skin and emotion-keyed head motion adapted from [`cgro00/desk-robot`](https://github.com/cgro00/desk-robot) (MIT License) for Dotty on M5Stack CoreS3 (`fw-v1.3.5`+).

## Avatar Skin (`DeskRobotAvatar`)

- **Files (firmware `feat/desk-robot-avatar` branch):**
  - `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.h`
  - `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.cpp`
- **Renderer:** 2× RGB565 LVGL canvas (`256×160` in PSRAM, centered on the `320×240` IPS screen) with color-accented flourishes (pink blush/hearts, blue tear, orange steam, golden sparkles/`!`, mint `?`, periwinkle thinking dots, mint-green active-listening ear-side sound ripples, blue-grey sleep `Zzz`), autonomous glint pupils, blinks/double-blinks, saccades, and mouth synced to `SpeakingModifier`.
- **Active listening:** Entering `LISTENING` lifts/widens eyes into an attentive look and draws ear-side sound ripples across all four desk-robot skins (`rocky`, `bean`, `blocky`, `visor`) — gently pulsing when the mic is open and quiet, scaling continuously with live voice energy from `SoundLocalizer` (`kLiveFullScale = 2.5e9`, with 300 ms onset blanking after playback drain / wake chime), and biasing toward the detected speaker side when off-axis IID exceeds the `0.08` deadzone (symmetric voice-reactive fallback when centered or at normal desk distance where CoreS3's ~3 cm mic spacing yields small IID). Immediately yields to `thinking` (3 dots), non-neutral `llm` emotions, `SPEAKING`, `STANDBY`, or `sleep`.
- **Dual-mic stereo capture & AFE:** `CoreS3AudioCodec` captures gain-matched stereo (`MIC1` + `MIC2` at +30 dB, `AUDIO_INPUT_REFERENCE false`) so `SoundLocalizer` receives raw interleaved L/R frames before AFE. Both `AfeWakeWord` and `AfeAudioProcessor` use `esp-sr` input format `"MN"` (1 mic + 1 unused channel) so AFE runs the lightweight 1-mic pipeline without 2-mic BSS CPU0 contention.
- **Built-in skins / face packs:** `rocky` (default), `bean`, `blocky`, `visor`, and `default` (original StackChan `DefaultAvatar`).
- **Emotions:** Supports all 12 `desk-robot` expressions via `Avatar::setEmotionByName()` (`neutral`, `happy`, `laughing` → `excited`, `sad`/`crying`, `angry`, `surprised`, `sleepy`, `thinking`, `curious`, `doubtful`/`skeptical`, `loving`/`love`, `confused`).
- **Runtime switching & persistence:** Saved in NVS under `display/avatar_skin`.
  - `self.robot.set_avatar_skin` (`skin`: `"rocky"` | `"bean"` | `"blocky"` | `"visor"` | `"default"`)
  - `self.robot.get_avatar_skin`

## Body Language (`BodyLanguageModifier`)

- **Files:**
  - `firmware/firmware/main/stackchan/modifiers/body_language.h`
  - `firmware/firmware/main/stackchan/modifiers/body_language.cpp`
- **Behavior:** Performs a one-shot directional head perk-up (`listen()`) on wake/listening entry (centered pitch-only when a face is already tracked or returning from `SPEAKING`), holds that attentive pose quietly while `kChatProfileListening` suppresses background servo motion during ASR, plays emotion-keyed head gestures when speaking begins, settles into each emotion's posture, sways/nods while talking, glances up-and-aside (`ponder()`) on `thinking`, and returns to pre-listening rest pose on `STANDBY`.
- **Servo safety & arbitration:** Clamped to `fw-v1.3.5` safe limits (`yaw -90°..+90°`, `pitch 3°..85°`) with a `12°` working floor so downward nods and sad droops are visible; yields cooperatively when `motion.isModifyLocked()` is held (security sweep, dance, camera capture); disables `SpeakingModifier`'s random head motion while enabled so modifiers never fight.
- **Runtime toggle & persistence:** Saved in NVS under `display/body_language` (default `true`).
  - `self.robot.set_body_language` (`enabled`: `true` | `false`)
