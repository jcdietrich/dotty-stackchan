"""Sleep scheduler — automatic bedtime and naptime windows in local time.

During configured half-open local-time windows ``[start, end)`` (default
bedtime 20:00–08:00 and naptime 14:00–15:00), Dotty defaults to privacy
``sleep`` unless explicitly woken. Active states (talk, story_time, dance,
security) and active perception (face_present, listening) are never
interrupted at window start; sleep waits until quiet ``idle``. An explicit
wake mid-window stays awake while active and returns to ``sleep`` after
``wake_idle_sec`` (default 15 min) of quiet ``idle``. Exiting a window wakes
a sleeping device silently to ``idle`` without disturbing manual daytime
sleeps initiated outside scheduled windows.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import Callable
from zoneinfo import ZoneInfo

from dispatch import XiaozhiAdminClient
from perception import PerceptionEvent, PerceptionState
from perception.state import is_ephemeral_device

log = logging.getLogger("dotty-behaviour.consumers.sleep_scheduler")

_ACTIVITY_EVENTS = frozenset(
    {
        "face_detected",
        "face_lost",
        "chat_status",
        "head_pet_started",
        "head_pet_ended",
        "wake_word_detected",
    }
)
_BUSY_STATES = frozenset({"talk", "story_time", "dance", "security"})


@dataclass(frozen=True)
class SleepWindow:
    """Half-open local-time window ``[start, end)``."""

    start: dt.time
    end: dt.time

    def contains(self, t: dt.time) -> bool:
        if self.start < self.end:
            return self.start <= t < self.end
        # Overnight wrap-around (e.g. 20:00-08:00)
        return t >= self.start or t < self.end


def _parse_hhmm(raw: str) -> dt.time | None:
    parts = raw.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return dt.time(hour, minute)


def parse_sleep_windows(raw: str) -> tuple[SleepWindow, ...]:
    """Parse comma-separated ``HH:MM-HH:MM`` local-time windows.

    Malformed or zero-length (``start == end``) tokens are logged and skipped.
    """
    windows: list[SleepWindow] = []
    for token in (raw or "").split(","):
        token = token.strip()
        if not token:
            continue
        parts = token.split("-")
        if len(parts) != 2:
            log.warning("sleep_scheduler: ignoring malformed window %r", token)
            continue
        start = _parse_hhmm(parts[0])
        end = _parse_hhmm(parts[1])
        if start is None or end is None or start == end:
            log.warning("sleep_scheduler: ignoring invalid window %r", token)
            continue
        windows.append(SleepWindow(start=start, end=end))
    return tuple(windows)


@dataclass
class _DeviceScheduleState:
    last_state: str = "idle"
    last_in_window: bool = False
    woken_in_window: bool = False
    last_activity_t: float = 0.0
    pending_wake: bool = False
    last_dispatch_t: float = 0.0
    last_dispatch_target: str = ""
    last_firmware_ts_ms: float | None = None
    reboot_pending: bool = False


class SleepScheduler:
    """Periodic + event-driven consumer enforcing daily sleep windows."""

    def __init__(
        self,
        state: PerceptionState,
        xiaozhi: XiaozhiAdminClient,
        *,
        windows: tuple[SleepWindow, ...],
        tz: ZoneInfo,
        wake_idle_sec: float = 900.0,
        tick_sec: float = 30.0,
        retry_cooldown_sec: float = 30.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._state = state
        self._xiaozhi = xiaozhi
        self._windows = windows
        self._tz = tz
        self._wake_idle_sec = wake_idle_sec
        self._tick_sec = tick_sec
        self._retry_cooldown_sec = retry_cooldown_sec
        self._clock = clock
        self._devices: dict[str, _DeviceScheduleState] = {}
        self._seed_from_perception_state()

    def _in_window_at(self, epoch_s: float) -> bool:
        if not self._windows:
            return False
        local_time = dt.datetime.fromtimestamp(epoch_s, tz=self._tz).time()
        return any(w.contains(local_time) for w in self._windows)

    def _seed_from_perception_state(self) -> None:
        """Seed per-device tracking from already-known PerceptionState entries.

        ``routes/perception.py`` mutates ``PerceptionState.state`` before
        broadcasting events, so we must know each device's prior mutex state
        before the first ``state_changed`` arrives. For restored ``sleep``
        entries with a positive ``last_state_change_t``, seed
        ``last_in_window`` from that timestamp so a daemon restart across
        08:00/15:00 still wakes the scheduled sleep while leaving manual
        daytime sleeps untouched.
        """
        for device_id, pstate in self._state.state.items():
            if is_ephemeral_device(device_id):
                continue
            current = (pstate.get("current_state") or "").strip().lower()
            if not current:
                continue
            last_change_t = pstate.get("last_state_change_t", 0.0)
            in_win = False
            if (
                current == "sleep"
                and isinstance(last_change_t, (int, float))
                and not isinstance(last_change_t, bool)
                and last_change_t > 0.0
            ):
                in_win = self._in_window_at(float(last_change_t))
            self._devices[device_id] = _DeviceScheduleState(
                last_state=current,
                last_in_window=in_win,
            )

    def _ensure_device(self, device_id: str, current_state: str) -> _DeviceScheduleState:
        dev = self._devices.get(device_id)
        if dev is None:
            dev = _DeviceScheduleState(last_state=current_state)
            self._devices[device_id] = dev
        return dev

    def is_woken_in_window(self, device_id: str) -> bool:
        dev = self._devices.get(device_id)
        return bool(dev and dev.woken_in_window)

    def _is_quiet_idle(self, pstate: dict) -> bool:
        current = (pstate.get("current_state") or "").strip().lower()
        return (
            current == "idle"
            and not pstate.get("face_present")
            and not pstate.get("listening")
            and not pstate.get("dance_active")
        )

    def _can_dispatch(self, dev: _DeviceScheduleState, target: str, now: float) -> bool:
        if dev.last_dispatch_target != target:
            return True
        return (now - dev.last_dispatch_t) >= self._retry_cooldown_sec

    async def _dispatch_state(
        self,
        device_id: str,
        dev: _DeviceScheduleState,
        target: str,
        now: float,
        *,
        end_session: bool | None = None,
    ) -> bool:
        if not self._can_dispatch(dev, target, now):
            return False
        dev.last_dispatch_t = now
        dev.last_dispatch_target = target
        ok = await self._xiaozhi.set_state(
            device_id, target, end_session=end_session
        )
        if ok:
            log.info("sleep_scheduler: device=%s -> %s", device_id, target)
        return ok

    def _handle_event(self, event: PerceptionEvent) -> bool:
        """Update per-device state from a bus event.

        Returns True if the event warrants an immediate schedule evaluation.
        """
        device_id = event.device_id
        if not device_id or is_ephemeral_device(device_id):
            return False
        pstate = self._state.state.get(device_id)
        if not pstate or not pstate.get("current_state"):
            return False

        now = self._clock()
        in_window = self._in_window_at(now)
        current = (pstate.get("current_state") or "idle").strip().lower()
        dev = self._ensure_device(device_id, current)

        # Track firmware_ts_ms to distinguish a firmware reboot from an
        # explicit wake during a sleep window. Latch reboot_pending if another
        # event arrives from the freshly-booted device before state_changed.
        fw_ts = event.data.get("firmware_ts_ms")
        if isinstance(fw_ts, (int, float)) and not isinstance(fw_ts, bool):
            if (
                dev.last_firmware_ts_ms is not None
                and float(fw_ts) < dev.last_firmware_ts_ms
                and dev.last_state == "sleep"
            ):
                dev.reboot_pending = True
            dev.last_firmware_ts_ms = float(fw_ts)

        if event.name == "state_changed":
            prev = dev.last_state
            new_state = (event.data.get("state") or current).strip().lower()
            is_reboot = dev.reboot_pending
            dev.reboot_pending = False
            dev.last_state = new_state
            if new_state == "sleep":
                dev.woken_in_window = False
                if in_window:
                    dev.last_in_window = True
                if prev != "sleep":
                    # Fresh transition into sleep cancels any stale pending wake.
                    dev.pending_wake = False
                    return False
                # Redundant sleep re-emit (e.g. WS reconnect): if a wake is
                # pending, retry immediately now that the WS is open.
                return dev.pending_wake
            # Leaving sleep
            if prev == "sleep":
                dev.pending_wake = False
                if in_window and not is_reboot:
                    dev.woken_in_window = True
                    dev.last_activity_t = now
                    log.info(
                        "sleep_scheduler: device=%s explicitly woken in window "
                        "(re-sleep after %.0fs idle)",
                        device_id,
                        self._wake_idle_sec,
                    )
                    return False
                # Firmware reboot mid-window -> evaluate immediately to re-sleep.
                return in_window
            # Exiting a busy state back to idle refreshes activity timer.
            if new_state == "idle" and prev in _BUSY_STATES:
                if dev.woken_in_window:
                    dev.last_activity_t = now
                return True
            if new_state in _BUSY_STATES and dev.woken_in_window:
                dev.last_activity_t = now
            return False

        if event.name in _ACTIVITY_EVENTS:
            if dev.woken_in_window:
                dev.last_activity_t = now
            # face_lost or listening=False may unblock a deferred sleep.
            if event.name == "face_lost":
                return in_window
            if event.name == "chat_status" and not event.data.get("listening"):
                return in_window
            return False

        return False

    async def evaluate_device(self, device_id: str) -> None:
        if not device_id or is_ephemeral_device(device_id):
            return
        pstate = self._state.state.get(device_id)
        if not pstate or not pstate.get("current_state"):
            return

        now = self._clock()
        in_window = self._in_window_at(now)
        current = (pstate.get("current_state") or "").strip().lower()
        dev = self._ensure_device(device_id, current)
        was_in_window = dev.last_in_window
        dev.last_in_window = in_window

        if in_window:
            dev.pending_wake = False
            if current == "sleep":
                dev.woken_in_window = False
                return
            if not self._is_quiet_idle(pstate):
                if dev.woken_in_window:
                    dev.last_activity_t = now
                return
            if dev.woken_in_window:
                if (now - dev.last_activity_t) < self._wake_idle_sec:
                    return
                ok = await self._dispatch_state(device_id, dev, "sleep", now)
                if ok:
                    dev.woken_in_window = False
                return
            await self._dispatch_state(device_id, dev, "sleep", now)
            return

        # Outside all sleep windows
        dev.woken_in_window = False
        if was_in_window and current == "sleep":
            dev.pending_wake = True

        if dev.pending_wake:
            if current != "sleep":
                dev.pending_wake = False
                return
            ok = await self._dispatch_state(
                device_id, dev, "idle", now, end_session=False
            )
            if ok:
                dev.pending_wake = False

    async def evaluate_all(self) -> None:
        for device_id in list(self._state.state.keys()):
            await self.evaluate_device(device_id)

    async def run(self) -> None:
        log.info(
            "sleep scheduler started (windows=%d wake_idle=%.0fs tick=%.0fs)",
            len(self._windows),
            self._wake_idle_sec,
            self._tick_sec,
        )
        q = self._state.subscribe()
        loop = asyncio.get_running_loop()
        try:
            await self.evaluate_all()
            next_tick = loop.time() + self._tick_sec
            while True:
                remaining = max(0.0, next_tick - loop.time())
                try:
                    event = await asyncio.wait_for(q.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    await self.evaluate_all()
                    next_tick = loop.time() + self._tick_sec
                    continue
                if self._handle_event(event):
                    await self.evaluate_device(event.device_id)
                if loop.time() >= next_tick:
                    await self.evaluate_all()
                    next_tick = loop.time() + self._tick_sec
        except asyncio.CancelledError:
            log.info("sleep scheduler cancelled")
            raise
        except Exception:
            log.exception("sleep scheduler crashed")
        finally:
            self._state.unsubscribe(q)
