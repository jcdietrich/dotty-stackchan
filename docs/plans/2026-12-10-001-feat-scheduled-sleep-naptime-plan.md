---
title: Scheduled Bedtime and Naptime - Plan
type: feat
date: 2026-12-10
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
---

# Scheduled Bedtime and Naptime - Plan

## Goal Capsule

- **Objective:** Add a configurable daily sleep schedule to `dotty-behaviour` with default bedtime (20:00–08:00) and naptime (14:00–15:00) in local time, defaulting to privacy `sleep` unless explicitly woken, and re-enable the perception event relay in `xiaozhi-server` that the scheduler depends on.
- **Authority hierarchy:** Product behavior is governed by `## Product Contract` (`R1`–`R9`); technical mechanism is governed by `## Planning Contract` (`KTD1`–`KTD9`).
- **Execution profile:** Standard Python service feature in `dotty-behaviour` plus a one-line relay fix in `custom-providers/xiaozhi-patches` and targeted HAOS app sync.
- **Stop conditions:** Stop and surface to the user if re-enabling the perception event relay causes unexpected side effects in `xiaozhi-server` or if a firmware-side bug prevents `set_state("idle")` from waking privacy `sleep`.
- **Tail ownership:** Verify unit tests, targeted HAOS sync, and doc updates; follow repo commit/PR conventions.

---

## Product Contract

### Summary

Add a configurable daily sleep schedule to the behaviour daemon with default windows for bedtime (20:00–08:00) and naptime (14:00–15:00) in local time. During scheduled windows Dotty defaults to privacy `sleep`, defers sleep while busy, returns to `sleep` after 15 minutes of idle if explicitly woken, and wakes silently to `idle` when each window ends.

### Problem Frame

Dotty currently enters `sleep` only on explicit voice commands (`"goodnight dotty"`, `"go to sleep"`) or dashboard state changes. Left unattended overnight or during afternoon quiet hours, Dotty stays in `idle`, running camera face detection, idle head motion, and idle photography continuously. Families need Dotty to follow a predictable bedtime and naptime routine automatically while still allowing a parent or child to wake Dotty on demand.

### Requirements

**Schedule and Configuration**

- R1. Support configurable daily sleep windows in local time (`TZ` / `config.LOCAL_TZ`), defaulting to bedtime `20:00-08:00` and naptime `14:00-15:00`, controlled by environment variables with a master enable switch defaulting to enabled.
- R2. Treat each window as a half-open local-time interval `[start, end)` supporting both overnight wrap-around (`start > end`) and same-day (`start < end`) windows, and evaluate active status as the union of all valid configured windows.
- R3. Ignore malformed or zero-length window tokens with a warning log rather than failing startup; disable scheduling cleanly when no valid windows remain.

**Window Entry and Busy Deferral**

- R4. When inside an active sleep window and the device is in quiet `idle` (no active face, listening, or dance) without an active wake override, transition the device to `sleep`.
- R5. Never interrupt active states (`talk`, `story_time`, `dance`, `security`) or active perception (`face_present` or `listening`) at window start; defer sleep until the device returns to quiet `idle`.

**Explicit Wake and Idle Re-Sleep**

- R6. When a device is explicitly woken (`sleep` to non-`sleep`) during an active sleep window, keep it awake while active and return it to `sleep` automatically after a configurable idle timeout (default 15 minutes) in quiet `idle`.
- R7. Refresh the wake idle timer on user or session activity (face presence/detection, chat status, head pet, wake word, or exiting a busy state back to `idle`), and clear the wake override immediately if the device returns to `sleep`.

**Window Exit and Manual Sleep Preservation**

- R8. When transitioning from inside a sleep window to outside all windows (08:00 / 15:00 by default), silently transition any sleeping device to `idle` with no spoken greeting.
- R9. Preserve manual daytime sleeps initiated outside scheduled windows; automatic wake triggers only on exiting a scheduled window, not continuously outside windows.

### Acceptance Examples

- AE1. Normal bedtime entry
  - **Covers:** R1, R2, R4
  - **Given:** Dotty is in quiet `idle` at 19:59 local time.
  - **When:** Local time reaches 20:00.
  - **Then:** The scheduler dispatches `set_state(device_id, "sleep")`.
- AE2. Busy deferral at window start
  - **Covers:** R4, R5
  - **Given:** Dotty is in `talk` at 20:00.
  - **When:** The conversation ends and Dotty returns to quiet `idle` at 20:04.
  - **Then:** No `sleep` command fires at 20:00; `set_state(device_id, "sleep")` fires after Dotty returns to quiet `idle`.
- AE3. Explicit wake mid-window and 15-minute idle re-sleep
  - **Covers:** R6, R7
  - **Given:** Dotty is in `sleep` at 21:00 and a user taps its head (`state_changed` → `idle`).
  - **When:** The user chats until 21:20 (`talk` → `idle`) and then leaves the room.
  - **Then:** Dotty stays awake throughout the chat and for 15 minutes after 21:20, then returns to `sleep` at 21:35.
- AE4. Silent wake at window end vs. manual daytime sleep
  - **Covers:** R8, R9
  - **Given:** Dotty is in `sleep` at 14:59 during naptime; separately, Dotty is manually told `"go to sleep"` at 10:00.
  - **When:** Local time reaches 15:00 (nap end) and 10:05 (outside windows).
  - **Then:** At 15:00 Dotty silently transitions to `idle`; at 10:05 Dotty remains in `sleep`.
- AE5. Daemon restart across a window boundary
  - **Covers:** R8, R9
  - **Given:** Dotty entered `sleep` at 20:00 (`last_state_change_t` persisted in `perception-state.json`) and `dotty-behaviour` restarts at 08:05.
  - **When:** `SleepScheduler` initializes at 08:05.
  - **Then:** Seeing `current_state == "sleep"` with `last_state_change_t` inside a sleep window while now is outside all windows, the scheduler wakes Dotty silently to `idle`.

### Scope Boundaries

- **Out of scope:** Firmware changes on the ESP32, dashboard UI status or schedule editor, HAOS add-on UI options schema changes, and spoken wake-up greetings.
- **Deferred to follow-up work:** Full repository-wide HAOS sync (`scripts/sync-haos.sh`) for unrelated pre-existing drift in `bridge/`, `personas/`, and `songs/`.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Behaviour-daemon consumer (`SleepScheduler`)** — Implement scheduling as a new consumer in `dotty-behaviour/consumers/sleep_scheduler.py` wired into `dotty-behaviour/main.py`, following the `SceneSynthesisLoop` event-plus-tick pattern. (session-settled: user-directed — chosen over firmware-resident `StateManager` scheduling and external cron/Home Assistant automation: avoids firmware flashing/SNTP plumbing while handling busy deferral and idle re-sleep cleanly.)
- KTD2. **Env-var-only configuration** — Expose `SLEEP_SCHEDULE_ENABLED`, `SLEEP_SCHEDULE_WINDOWS`, `SLEEP_SCHEDULE_WAKE_IDLE_SEC`, and `SLEEP_SCHEDULE_TICK_SEC` in `dotty-behaviour/config.py` using `config.LOCAL_TZ`. (session-settled: user-directed — chosen over dashboard UI status/editing: keeps scope minimal and matches existing consumer knobs.)
- KTD3. **Re-enable `xiaozhi-server` perception event POST relay** — Uncomment `_spawn(asyncio.to_thread(_post), name="perception_event_post")` in `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py`. Without this relay, `dotty-behaviour` never receives `state_changed`, `face_detected`, `head_pet_started`, or `chat_status`, breaking busy deferral, wake detection, and scheduled wake. Leave `room_view_capture` commented out as-is.
- KTD4. **Seed per-device `last_state` and `last_in_window` from `PerceptionState` at startup** — `routes/perception.py` calls `state.update_state()` before `state.broadcast()`, so consumers cannot compare against `state.current_device_state()` to detect transitions. Seed `last_state` from `state.state` on startup so a mid-window `sleep` → `idle` wake is recognized immediately. For devices restored in `"sleep"`, derive initial `last_in_window` from whether `last_state_change_t` fell inside a sleep window only when `last_state_change_t > 0` (otherwise default `last_in_window` to `False`), so a daemon restart across 08:00 or 15:00 still triggers `pending_wake` (AE5) without waking manual daytime sleeps or zero-timestamp entries.
- KTD5. **Gate device eligibility on known `PerceptionState.state`** — Evaluate non-ephemeral devices (`not is_ephemeral_device(device_id)`) whose `current_state` is recorded in `PerceptionState.state`. Do not dispatch `sleep` to devices seen only via `xiaozhi.list_devices()` with no `PerceptionState` entry, because `current_device_state()` defaults to `"idle"` and could interrupt an active `talk`/`story_time`/`security` session before `reemitState()` lands.
- KTD6. **Keep WebSocket open on scheduled wake (`end_session=False`)** — Add an optional `end_session: bool | None = None` parameter to `XiaozhiAdminClient.set_state()` and pass `end_session=False` for scheduled `idle` wakes. Privacy sleep already holds firmware in `kDeviceStateIdle`, so closing the WS 0.5 s after sending MCP risks dropping the `state_changed("idle")` echo and triggering spurious retries.
- KTD7. **Target-keyed retry cooldown and `pending_wake` latch** — Track `(last_dispatch_t, last_dispatch_target)` per device so retry throttling (`retry_cooldown_sec`, default 30 s) only suppresses duplicate dispatches for the same target state and never delays a boundary `"idle"` wake behind a prior `"sleep"` attempt. Keep a `pending_wake` flag on window exit until `set_state(device_id, "idle")` succeeds or the device leaves `sleep` or re-enters a window.
- KTD8. **Ignore firmware reboot rollbacks as explicit wakes** — Track `last_firmware_ts_ms` from `event.data.get("firmware_ts_ms")`. If `state_changed("idle")` arrives during a sleep window with `firmware_ts_ms` lower than the previous event for that device, treat it as a firmware reboot rather than an explicit wake and allow immediate re-sleep instead of waiting 15 minutes.
- KTD9. **Prevent `SleepDreamer` timer resets on redundant `sleep` re-emits** — In `dotty-behaviour/consumers/sleep_dreamer.py`, ignore `state_changed("sleep")` when `device_id` already has pending dream tasks. Firmware's 120 s `IsTimeout()` reconnect loop re-emits `state_changed("sleep")` every ~2 min, which otherwise cancels and restarts the 2 h / 4 h / 6 h dream timers indefinitely.

### High-Level Technical Design

```mermaid
stateDiagram-v2
    [*] --> OutsideWindow
    OutsideWindow --> InWindow_Idle : window starts (20:00 / 14:00)
    InWindow_Idle --> Sleeping : quiet idle -> set_state("sleep")
    InWindow_Idle --> InWindow_Busy : talk / story_time / dance / security / face / listening
    InWindow_Busy --> InWindow_Idle : returns to quiet idle
    Sleeping --> WokenInWindow : state_changed(sleep -> non-sleep) [not reboot]
    WokenInWindow --> WokenInWindow : activity refreshes last_activity_t
    WokenInWindow --> Sleeping : quiet idle >= 15 min -> set_state("sleep")
    WokenInWindow --> Sleeping : manual sleep
    Sleeping --> OutsideWindow : window ends (08:00 / 15:00) -> set_state("idle", end_session=false)
    WokenInWindow --> OutsideWindow : window ends -> clear override
    InWindow_Idle --> OutsideWindow : window ends
```

### Risks and Dependencies

- **Perception relay side effects (Medium):** Re-enabling `perception_event_post` in `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` restores event delivery to all `dotty-behaviour` consumers (`FaceGreeter`, `FaceLostAborter`, `PurrPlayer`, `SleepDreamer`, `SceneSynthesisLoop`). Verify no unintended greeting/purr regressions during UAT; `FaceGreeter` already enforces a 2-hour cooldown and `SOUND_TURN_ENABLED` defaults to `0`.
- **WebSocket momentarily closed while idle (Low):** `POST /xiaozhi/admin/set-state` returns 503 if the device's WS is closed. Firmware's `idle_motion` and 30 s idle reconnect loop reopen the WS automatically; `SleepScheduler`'s tick/event retry (KTD7) handles transient 503s cleanly.
- **Pre-existing HAOS app drift (Low):** `scripts/sync-haos.sh --check` currently fails on unrelated files in `hassio/dotty/app/`. U5 copies only the touched files into `hassio/dotty/app/` so the diff stays scoped; full HAOS sync remains separate follow-up work.
- **Pre-existing pytest environment failure (Low):** Three tests in `dotty-behaviour/tests/test_routes_jane.py` fail locally when `/var/lib/dotty-bridge/state/kid-mode` is absent because `config.kid_mode_on()` fails closed. Run with `DOTTY_KID_MODE_STATE` pointing to a `false` temp file or note those 3 pre-existing failures during verification.

### Sources and Research

- Upstream design spec: `docs/superpowers/specs/2026-12-10-sleep-schedule-design.md`
- Event+tick consumer pattern: `dotty-behaviour/consumers/scene_synthesis.py`
- Clock injection pattern: `dotty-behaviour/greeter/greeter.py` and `dotty-behaviour/tests/test_greeter.py`
- State persistence and bus ordering: `dotty-behaviour/perception/state.py`, `dotty-behaviour/routes/perception.py`
- Admin dispatch and `end_session` behavior: `dotty-behaviour/dispatch/xiaozhi.py`, `custom-providers/xiaozhi-patches/http_server.py`
- Disabled perception relay: `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py`
- Dream scheduling during sleep: `dotty-behaviour/consumers/sleep_dreamer.py`

---

## Implementation Units

### U1. Re-enable perception relay and extend `XiaozhiAdminClient.set_state`

- **Goal:** Restore perception event delivery from `xiaozhi-server` to `dotty-behaviour` and allow `set_state` callers to pass `end_session=False`.
- **Requirements:** R4, R5, R6, R7, R8
- **Dependencies:** None
- **Files:**
  - Modify: `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py`
  - Modify: `dotty-behaviour/dispatch/xiaozhi.py`
  - Modify: `dotty-behaviour/tests/_fakes.py`
  - Modify: `dotty-behaviour/tests/test_dispatch_xiaozhi.py`
- **Approach:**
  1. Uncomment `_spawn(asyncio.to_thread(_post), name="perception_event_post")` in `EventTextMessageHandler.handle` per KTD3 and remove the early `return` on `cstate == "talk"` (skipping only the `room_view` capture branch) so `face_detected` events during `talk` still reach the perception relay; leave `room_view_capture` commented out.
  2. Add optional `end_session: bool | None = None` to `XiaozhiAdminClient.set_state` per KTD6, including `"end_session": end_session` in the JSON payload only when not `None`.
  3. Extend `FakeXiaozhi` in `dotty-behaviour/tests/_fakes.py` with `set_state_result: bool = True` and optional `end_session` recording on `set_state_calls`.
- **Test Scenarios:**
  - `XiaozhiAdminClient.set_state("dev-1", "sleep")` omits `end_session` from POST payload (backward compatibility).
  - `XiaozhiAdminClient.set_state("dev-1", "idle", end_session=False)` includes `"end_session": False` in POST payload.
- **Verification:** Dispatch unit tests pass in `dotty-behaviour/.venv/bin/pytest`.

### U2. Add sleep schedule configuration and `SleepWindow` parser

- **Goal:** Expose env-var configuration for the sleep schedule and parse local-time window strings reliably.
- **Requirements:** R1, R2, R3
- **Dependencies:** None
- **Files:**
  - Modify: `dotty-behaviour/config.py`
  - Create: `dotty-behaviour/consumers/sleep_scheduler.py` (window dataclass + `parse_sleep_windows` helper, completed with `SleepScheduler` in U3)
  - Modify: `dotty-behaviour/tests/test_config.py`
- **Approach:**
  1. Add `SLEEP_SCHEDULE_ENABLED`, `SLEEP_SCHEDULE_WINDOWS`, `SLEEP_SCHEDULE_WAKE_IDLE_SEC`, and `SLEEP_SCHEDULE_TICK_SEC` to `dotty-behaviour/config.py` per KTD2.
  2. Define an immutable `SleepWindow(start: dt.time, end: dt.time)` with `contains(t: dt.time) -> bool` implementing half-open `[start, end)` semantics for both same-day and overnight wrap-around windows per R2.
  3. Implement `parse_sleep_windows(raw: str) -> tuple[SleepWindow, ...]` skipping malformed or zero-length tokens with a warning log per R3.
- **Test Scenarios:**
  - Default env vars resolve to enabled, `"20:00-08:00,14:00-15:00"`, `900.0`, `30.0`; overrides via env vars take effect.
  - Overnight window `20:00-08:00`: `19:59` false, `20:00` true, `00:00` true, `07:59` true, `08:00` false.
  - Same-day window `14:00-15:00`: `13:59` false, `14:00` true, `14:59` true, `15:00` false.
  - Empty string returns empty tuple; malformed tokens (`"bad"`, `"25:00-08:00"`, `"14:00-14:00"`) are skipped without raising while valid siblings still parse.
- **Verification:** Config subprocess tests and window-parsing unit tests pass.

### U3. Implement `SleepScheduler` consumer and harden `SleepDreamer`

- **Goal:** Build the `SleepScheduler` consumer handling window entry, busy deferral, explicit wake with 15-minute idle re-sleep, silent window-exit wake, restart recovery, and retry logic; prevent `SleepDreamer` from resetting timers on redundant `sleep` re-emits.
- **Requirements:** R1, R2, R3, R4, R5, R6, R7, R8, R9
- **Dependencies:** U1, U2
- **Files:**
  - Modify: `dotty-behaviour/consumers/sleep_scheduler.py`
  - Modify: `dotty-behaviour/consumers/sleep_dreamer.py`
  - Create: `dotty-behaviour/tests/test_consumer_sleep_scheduler.py`
  - Modify: `dotty-behaviour/tests/test_consumer_sleep_dreamer.py`
- **Approach:**
  1. Implement `SleepScheduler` following `SceneSynthesisLoop`'s `asyncio.wait_for(q.get(), timeout=tick_sec)` pattern with injectable `clock: Callable[[], float] = time.time` and `tz: ZoneInfo` (using `clock()` consistently for both current-time evaluation and `last_activity_t`/`last_dispatch_t`).
  2. Seed per-device `last_state` and `last_in_window` from `PerceptionState.state` on startup per KTD4 (using `last_state_change_t` only when `> 0`); ignore ephemeral devices and unknown devices per KTD5.
  3. On `state_changed`, `face_detected`, `face_lost`, `chat_status`, `head_pet_started`, `head_pet_ended`, and `wake_word_detected`, update per-device tracking per R6, R7, and KTD8 (detecting firmware reboot via decreasing `firmware_ts_ms`).
  4. On tick and after relevant events, evaluate every tracked device: defer sleep while busy (R5), dispatch `set_state(did, "sleep")` when due (R4, R6), dispatch `set_state(did, "idle", end_session=False)` on window exit with `pending_wake` retry (R8, KTD6, KTD7), and leave manual daytime sleeps untouched (R9).
  5. In `SleepDreamer.run()`, skip `_schedule(device_id)` when `new_state == "sleep"` and `device_id in self._pending` per KTD9.
- **Test Scenarios:**
  - Bedtime (20:00) and naptime (14:00) entry while quiet `idle` dispatches `set_state(did, "sleep")`.
  - Busy states (`talk`, `story_time`, `dance`, `security`) and active flags (`face_present`, `listening`) defer sleep until the device returns to quiet `idle`.
  - Explicit wake (`sleep` → `idle`) mid-window sets wake override; stays awake for <15 min; activity events (`face_detected`, `chat_status`, `head_pet_started`, busy→`idle` exit) reset the 15-min timer; re-sleeps once quiet idle reaches 15 min.
  - Firmware reboot mid-window (decreasing `firmware_ts_ms` on `sleep` → `idle`) re-sleeps immediately without waiting 15 min.
  - Manual re-sleep mid-window clears wake override cleanly.
  - Window exit (08:00 and 15:00) dispatches `set_state(did, "idle", end_session=False)` silently; failed wake dispatch retries on next tick via `pending_wake`.
  - Target-keyed retry cooldown prevents spamming duplicate `sleep` calls while allowing immediate `"idle"` wake at boundary.
  - Manual sleep started outside a window (e.g. 10:00) is NOT woken on subsequent ticks.
  - Daemon restart at 08:05 with persisted `current_state == "sleep"` and `last_state_change_t` at 20:00 wakes Dotty to `idle`; restart at 10:30 with `last_state_change_t` at 10:00 leaves Dotty asleep.
  - Ephemeral device IDs (`probe-1`, `unknown`) are ignored.
  - `SleepDreamer` does not cancel/reschedule pending dreams on redundant `state_changed("sleep")` re-emits.
- **Verification:** `test_consumer_sleep_scheduler.py` and `SleepDreamer` tests pass with zero flakiness.

### U4. Wire `SleepScheduler` into `dotty-behaviour` and update documentation

- **Goal:** Register `SleepScheduler` in the consumer package and FastAPI lifespan, and update architecture/mode docs.
- **Requirements:** R1, R3
- **Dependencies:** U2, U3
- **Files:**
  - Modify: `dotty-behaviour/consumers/__init__.py`
  - Modify: `dotty-behaviour/main.py`
  - Create: `dotty-behaviour/tests/test_main.py`
  - Modify: `docs/modes.md`
  - Modify: `docs/architecture.md`
  - Modify: `docs/protocols.md`
  - Modify: `dotty-behaviour/README.md`
- **Approach:**
  1. Export `SleepScheduler` from `dotty-behaviour/consumers/__init__.py`.
  2. In `dotty-behaviour/main.py` (`lifespan`), conditionally append `SleepScheduler` per KTD1 when `config.SLEEP_SCHEDULE_ENABLED` and `parse_sleep_windows(config.SLEEP_SCHEDULE_WINDOWS)` is non-empty; log when disabled.
  3. Update consumer lists and counts in `docs/modes.md`, `docs/architecture.md`, `docs/protocols.md`, and `dotty-behaviour/README.md`, and document the default bedtime/naptime schedule in `docs/modes.md`.
- **Test Scenarios:**
  - App lifespan starts `SleepScheduler` when enabled and omits it cleanly when `SLEEP_SCHEDULE_ENABLED=0` or `SLEEP_SCHEDULE_WINDOWS=""`.
- **Verification:** Full `dotty-behaviour` pytest suite passes.

### U5. Targeted HAOS app sync for touched runtime files

- **Goal:** Keep `hassio/dotty/app/` in sync for the files modified by this plan without pulling in unrelated pre-existing HAOS drift.
- **Requirements:** R1
- **Dependencies:** U1, U2, U3, U4
- **Files:**
  - Modify: `hassio/dotty/app/dotty-behaviour/config.py`
  - Modify: `hassio/dotty/app/dotty-behaviour/main.py`
  - Modify: `hassio/dotty/app/dotty-behaviour/dispatch/xiaozhi.py`
  - Modify: `hassio/dotty/app/dotty-behaviour/consumers/__init__.py`
  - Create: `hassio/dotty/app/dotty-behaviour/consumers/sleep_scheduler.py`
  - Modify: `hassio/dotty/app/dotty-behaviour/consumers/sleep_dreamer.py`
  - Modify: `hassio/dotty/app/custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py`
- **Approach:**
  - Copy only the touched runtime files from repo root into their matching `hassio/dotty/app/` paths and confirm byte-for-byte parity on those files.
- **Test Scenarios:**
  - Test expectation: none -- mechanical mirror of files already unit-tested in U1–U4.
- **Verification:** `diff` shows zero differences between repo-root and `hassio/dotty/app/` for every file listed above.

---

## Verification Contract

| Gate | Command / Check | Scope |
|---|---|---|
| Sleep scheduler & dreamer tests | `cd dotty-behaviour && .venv/bin/pytest tests/test_consumer_sleep_scheduler.py tests/test_consumer_sleep_dreamer.py tests/test_config.py -q` | U2, U3 |
| Full `dotty-behaviour` test suite | `cd dotty-behaviour && DOTTY_KID_MODE_STATE=/tmp/dotty-kid-mode-off .venv/bin/pytest -q` (with `false` in temp file to avoid local host missing-file failures in `test_routes_jane.py`) | U1–U4 |
| Syntax check on `xiaozhi-patches` | `python3 -m py_compile custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` | U1 |
| Targeted HAOS parity check | `diff -u` on each mirrored file between repo root and `hassio/dotty/app/` | U5 |

---

## Definition of Done

- All implementation units (`U1`–`U5`) are complete and verified against the Verification Contract.
- All new and existing `dotty-behaviour` unit tests pass.
- `docs/modes.md`, `docs/architecture.md`, `docs/protocols.md`, and `dotty-behaviour/README.md` reflect `SleepScheduler` and the default bedtime/naptime schedule.
- No abandoned experimental code or unrelated HAOS drift files remain in the diff.
