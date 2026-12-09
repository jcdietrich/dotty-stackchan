# DeskRobotAvatar Skin & BodyLanguageModifier

Optional, runtime-swappable facial expression skin and emotion-keyed head motion adapted from [`cgro00/desk-robot`](https://github.com/cgro00/desk-robot) (MIT License) for Dotty on M5Stack CoreS3 (`fw-v1.3.5`+).

## Avatar Skin (`DeskRobotAvatar`)

- **Files (firmware `feat/desk-robot-avatar` branch):**
  - `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.h`
  - `firmware/firmware/main/stackchan/avatar/skins/desk_robot/desk_robot.cpp`
- **Renderer:** 2× RGB565 LVGL canvas (`256×160` in PSRAM, centered on the `320×240` IPS screen) with color-accented flourishes (pink blush/hearts, blue tear, orange steam, golden sparkles/`!`, mint `?`, periwinkle thinking dots, blue-grey sleep `Zzz`), autonomous glint pupils, blinks/double-blinks, saccades, and mouth synced to `SpeakingModifier`.
- **Built-in skins / face packs:** `rocky` (default), `bean`, `blocky`, `visor`, and `default` (original StackChan `DefaultAvatar`).
- **Emotions:** Supports all 12 `desk-robot` expressions via `Avatar::setEmotionByName()` (`neutral`, `happy`, `laughing` → `excited`, `sad`/`crying`, `angry`, `surprised`, `sleepy`, `thinking`, `curious`, `doubtful`/`skeptical`, `loving`/`love`, `confused`).
- **Runtime switching & persistence:** Saved in NVS under `display/avatar_skin`.
  - `self.robot.set_avatar_skin` (`skin`: `"rocky"` | `"bean"` | `"blocky"` | `"visor"` | `"default"`)
  - `self.robot.get_avatar_skin`

## Body Language (`BodyLanguageModifier`)

- **Files:**
  - `firmware/firmware/main/stackchan/modifiers/body_language.h`
  - `firmware/firmware/main/stackchan/modifiers/body_language.cpp`
- **Behavior:** Plays emotion-keyed head gestures when speaking begins, settles into each emotion's posture, sways/nods while talking, glances up-and-aside (`ponder()`) on `thinking`, and returns to rest pose on `STANDBY`/`LISTENING`.
- **Servo safety & arbitration:** Clamped to `fw-v1.3.5` safe limits (`yaw -90°..+90°`, `pitch 3°..85°`) with a `12°` working floor so downward nods and sad droops are visible; yields cooperatively when `motion.isModifyLocked()` is held (security sweep, dance, camera capture); disables `SpeakingModifier`'s random head motion while enabled so modifiers never fight.
- **Runtime toggle & persistence:** Saved in NVS under `display/body_language` (default `true`).
  - `self.robot.set_body_language` (`enabled`: `true` | `false`)
