# Scheduled Bedtime & Naptime (`SleepScheduler`) Design

**Date:** 2026-12-10  
**Scope:** `dotty-behaviour` perception consumer, configuration, tests, and HAOS app sync.

## Goal

Give Dotty a default daily sleep schedule — **bedtime 20:00–08:00** and **naptime 14:00–15:00** (local time) — where Dotty defaults to `sleep` during those windows unless explicitly woken. If woken mid-window, Dotty stays awake while active and returns to `sleep` automatically after 15 minutes of idle time. At window end (08:00 / 15:00), Dotty wakes silently to `idle`.

## Architecture

Add a new `SleepScheduler` consumer in `dotty-behaviour/consumers/sleep_scheduler.py`, wired into `dotty-behaviour/main.py` alongside `SleepDreamer` and `IdlePhotographer`.

- Runs as a single long-lived `asyncio.Task` subscribed to `PerceptionState`.
- Evaluates schedule windows in `config.LOCAL_TZ` on a periodic tick (`SLEEP_SCHEDULE_TICK_SEC`, default 30 s) and immediately whenever a relevant perception event arrives.
- Dispatches state changes via `XiaozhiAdminClient.set_state(device_id, "sleep" | "idle")`.
- Requires no firmware changes: firmware `StateManager` already implements privacy `sleep`, `xiaozhi-patches` keeps the WebSocket alive while asleep (`keep_alive_while_asleep`), and firmware's `idle_motion` lazy-opens the WebSocket every 15–30 s while idle.

## Configuration (`dotty-behaviour/config.py`)

| Env var | Default | Description |
|---|---|---|
| `SLEEP_SCHEDULE_ENABLED` | `"1"` | Master enable flag (`"1"` / `"true"` / `"True"`). |
| `SLEEP_SCHEDULE_WINDOWS` | `"20:00-08:00,14:00-15:00"` | Comma-separated 24h `HH:MM-HH:MM` windows in `LOCAL_TZ`. Empty disables scheduling. |
| `SLEEP_SCHEDULE_WAKE_IDLE_SEC` | `900.0` | Idle seconds after explicit wake + last activity before re-sleeping inside an active window (15 min). |
| `SLEEP_SCHEDULE_TICK_SEC` | `30.0` | Periodic schedule evaluation interval. |

### Window Parsing (`parse_sleep_windows`)

- Splits on `,`, strips whitespace, parses `HH:MM-HH:MM` (`00 <= HH <= 23`, `00 <= MM <= 59`).
- Malformed tokens or zero-length (`start == end`) tokens are logged as warnings and skipped.
- Half-open intervals `[start, end)`:
  - Same-day (`start < end`, e.g. `14:00-15:00`): active when `start <= now_time < end`.
  - Overnight (`start > end`, e.g. `20:00-08:00`): active when `now_time >= start or now_time < end`.

## State Machine & Behaviour (`SleepScheduler`)

### Target Devices

Evaluates every device ID present in `PerceptionState.state` plus any connected devices returned by `xiaozhi.list_devices()`, filtering out ephemeral/probe IDs via `is_ephemeral_device(device_id)`.

### Per-Device Tracking

For each device, `SleepScheduler` maintains:
- `last_state: str` — last observed mutex state (to detect `sleep` → non-`sleep` transitions).
- `woken_in_window: bool` — `True` when the device was explicitly woken during the current sleep window.
- `last_activity_t: float` — timestamp of the wake or most recent activity while `woken_in_window` is `True`.
- `last_in_window: bool` — whether the device was previously evaluated inside a sleep window (to detect the in-window → out-of-window exit edge).
- `last_dispatch_t: float` / `last_dispatch_target: str` — retry cooldown guard so a failed or still-in-flight `set_state` isn't spammed faster than `retry_cooldown_sec` (default 30 s).

### Transitions

1. **Inside a sleep window (`active_window is not None`):**
   - **Already in `sleep`:** Clear `woken_in_window`; do nothing.
   - **Explicit wake detected:** When a `state_changed` event transitions `sleep` → non-`sleep` while inside a window, set `woken_in_window = True` and `last_activity_t = now`.
   - **Activity while `woken_in_window` is `True`:** Any `face_detected`, `chat_status`, `head_pet_started`, or non-`idle` state (`talk`, `story_time`, `dance`, `security`), or `face_present` / `listening` being `True`, refreshes `last_activity_t = now`.
   - **Re-sleep after wake idle timeout:** When `woken_in_window` is `True`, `current_state == "idle"`, not `face_present`, not `listening`, not `dance_active`, and `now - last_activity_t >= wake_idle_sec`: dispatch `set_state(device_id, "sleep")`.
   - **Default sleep (not explicitly woken):** When `woken_in_window` is `False`, `current_state == "idle"`, not `face_present`, not `listening`, not `dance_active`: dispatch `set_state(device_id, "sleep")`.
   - **Busy deferral:** If `current_state` is `talk`, `story_time`, `dance`, or `security` (or `face_present` / `listening` is `True`), do **not** interrupt. As soon as the device returns to quiet `idle`, the event-driven check or next tick puts it to sleep.

2. **Exiting a sleep window (`last_in_window == True` and `active_window is None`):**
   - Clear `woken_in_window`.
   - If `current_state == "sleep"`, dispatch `set_state(device_id, "idle")` silently (no TTS).
   - Once `last_in_window` flips to `False`, subsequent ticks outside a window do not wake the device — preserving manual daytime sleeps (e.g., `"go to sleep"` at 10:00).
   - If the wake `set_state` fails on the boundary tick (returns `False`), keep `pending_wake[device_id] = True` so subsequent ticks retry until `set_state` succeeds or the device leaves `sleep` or re-enters a window.

3. **Retry & Error Handling:**
   - All `xiaozhi.set_state` calls are non-raising and return `bool`.
   - On failure (`False`), state is not assumed changed; the next tick or incoming event retries after `retry_cooldown_sec`.
   - On success (`True`), `last_dispatch_t` prevents duplicate dispatches before the firmware's `state_changed` event arrives back on the bus.

## Interactions with Existing Consumers

- **`SleepDreamer`:** Schedules dreams at 25/50/75% of `DREAM_WINDOW_SECONDS` (default 8 h → 2 h, 4 h, 6 h). Bedtime (12 h) runs dreams normally; naptime (1 h) wakes at 15:00 and cancels pending dreams before the first 2 h dream fires.
- **`IdlePhotographer`, `FaceGreeter`, `SoundTurner`, `PurrPlayer`:** All already gate on `current_state != "sleep"`.
- **HAOS App sync:** `scripts/sync-haos.sh` mirrors `dotty-behaviour/` into `hassio/dotty/app/dotty-behaviour/` and must be run after implementation.

## Verification & Testing

- Unit tests in `dotty-behaviour/tests/test_consumer_sleep_scheduler.py` using an injectable clock (`now_fn`) and `FakeXiaozhi`:
  1. Window parsing: overnight, same-day, boundary edges (`19:59`, `20:00`, `07:59`, `08:00`, `14:00`, `15:00`), empty/malformed strings.
  2. Window entry while `idle` → dispatches `sleep`.
  3. Busy deferral (`talk`, `story_time`, `dance`, `security`, `face_present`, `listening`) → waits until quiet `idle`, then dispatches `sleep`.
  4. Explicit wake mid-window → stays awake while active, activity events refresh timer, returns to `sleep` after `wake_idle_sec` of quiet `idle`.
  5. Manual re-sleep mid-window clears wake override.
  6. Window exit (08:00 / 15:00) → silently wakes `sleep` → `idle`; retries if `set_state` fails.
  7. Manual sleep outside any window (e.g. 10:00) → NOT auto-woken.
  8. Ephemeral device IDs ignored.
- Run full `dotty-behaviour` pytest suite and `scripts/sync-haos.sh --check`.
