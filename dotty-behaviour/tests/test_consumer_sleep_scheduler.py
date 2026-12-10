"""Tests for SleepWindow parsing and SleepScheduler consumer."""

from __future__ import annotations

import asyncio
import datetime as dt
from zoneinfo import ZoneInfo

from consumers.sleep_scheduler import (
    SleepScheduler,
    SleepWindow,
    parse_sleep_windows,
)
from perception import PerceptionEvent, PerceptionState

from ._fakes import FakeXiaozhi, let_consumer_settle

_TZ = ZoneInfo("America/Toronto")
_DEFAULT_WINDOWS = parse_sleep_windows("20:00-08:00,14:00-15:00")


def _ts(hour: int, minute: int = 0, *, day: int = 10) -> float:
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=_TZ).timestamp()


def _emit(
    state: PerceptionState,
    device_id: str,
    name: str,
    data: dict | None = None,
    ts: float = 0.0,
) -> None:
    payload = dict(data or {})
    state.update_state(device_id, name, payload, ts)
    state.broadcast(
        PerceptionEvent(device_id=device_id, name=name, data=payload, ts=ts)
    )


def _make_scheduler(
    state: PerceptionState,
    xiaozhi: FakeXiaozhi,
    clock_box: list[float],
    *,
    windows: tuple[SleepWindow, ...] = _DEFAULT_WINDOWS,
    wake_idle_sec: float = 900.0,
    tick_sec: float = 0.02,
    retry_cooldown_sec: float = 30.0,
) -> SleepScheduler:
    return SleepScheduler(
        state,
        xiaozhi,
        windows=windows,
        tz=_TZ,
        wake_idle_sec=wake_idle_sec,
        tick_sec=tick_sec,
        retry_cooldown_sec=retry_cooldown_sec,
        clock=lambda: clock_box[0],
    )


def test_parse_sleep_windows_default() -> None:
    windows = parse_sleep_windows("20:00-08:00,14:00-15:00")
    assert windows == (
        SleepWindow(dt.time(20, 0), dt.time(8, 0)),
        SleepWindow(dt.time(14, 0), dt.time(15, 0)),
    )


def test_sleep_window_overnight_boundaries() -> None:
    bedtime = SleepWindow(dt.time(20, 0), dt.time(8, 0))
    assert bedtime.contains(dt.time(19, 59)) is False
    assert bedtime.contains(dt.time(20, 0)) is True
    assert bedtime.contains(dt.time(23, 59)) is True
    assert bedtime.contains(dt.time(0, 0)) is True
    assert bedtime.contains(dt.time(7, 59)) is True
    assert bedtime.contains(dt.time(8, 0)) is False


def test_sleep_window_same_day_boundaries() -> None:
    nap = SleepWindow(dt.time(14, 0), dt.time(15, 0))
    assert nap.contains(dt.time(13, 59)) is False
    assert nap.contains(dt.time(14, 0)) is True
    assert nap.contains(dt.time(14, 59)) is True
    assert nap.contains(dt.time(15, 0)) is False


def test_parse_sleep_windows_empty_and_malformed() -> None:
    assert parse_sleep_windows("") == ()
    assert parse_sleep_windows("   ") == ()
    assert parse_sleep_windows("bad, 25:00-08:00, 14:00-14:00, 14:00-15:00") == (
        SleepWindow(dt.time(14, 0), dt.time(15, 0)),
    )


def test_bedtime_and_naptime_entry_while_idle() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(19, 59)]
        state.update_state("dotty-1", "state_changed", {"state": "idle"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock)

        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

        # Bedtime 20:00 -> sleep
        clock[0] = _ts(20, 0)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == [
            {"device_id": "dotty-1", "state": "sleep"}
        ]

        # Naptime 14:00 next day -> sleep
        xiaozhi.set_state_calls.clear()
        clock[0] = _ts(14, 0, day=11)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == [
            {"device_id": "dotty-1", "state": "sleep"}
        ]

    asyncio.run(go())


def test_busy_states_and_perception_defer_sleep_until_quiet_idle() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(20, 0)]
        sched = _make_scheduler(state, xiaozhi, clock)

        for busy in ("talk", "story_time", "dance", "security"):
            state.update_state("dotty-1", "state_changed", {"state": busy}, clock[0])
            await sched.evaluate_all()
            assert xiaozhi.set_state_calls == [], f"interrupted {busy}"

        # Back to idle but face_present=True -> still deferred
        state.update_state("dotty-1", "state_changed", {"state": "idle"}, clock[0])
        state.update_state("dotty-1", "face_detected", {}, clock[0])
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

        # Face lost, but listening=True -> still deferred
        state.update_state("dotty-1", "face_lost", {}, clock[0])
        state.update_state("dotty-1", "chat_status", {"listening": True}, clock[0])
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

        # Quiet idle -> now sleeps
        state.update_state("dotty-1", "chat_status", {"listening": False}, clock[0])
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == [
            {"device_id": "dotty-1", "state": "sleep"}
        ]

    asyncio.run(go())


def test_explicit_wake_mid_window_resleeps_after_idle_timeout() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(21, 0)]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, wake_idle_sec=900.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            # User taps head -> wakes to idle at 21:00
            _emit(state, "dotty-1", "state_changed", {"state": "idle", "firmware_ts_ms": 50000}, clock[0])
            await let_consumer_settle()
            assert xiaozhi.set_state_calls == []

            # 10 min later: user talks for 10 min (21:10 -> 21:20)
            clock[0] = _ts(21, 10)
            _emit(state, "dotty-1", "state_changed", {"state": "talk", "firmware_ts_ms": 650000}, clock[0])
            await let_consumer_settle()
            clock[0] = _ts(21, 20)
            _emit(state, "dotty-1", "state_changed", {"state": "idle", "firmware_ts_ms": 1250000}, clock[0])
            await let_consumer_settle()
            assert xiaozhi.set_state_calls == []

            # 14 min after talk ended (21:34) -> still awake
            clock[0] = _ts(21, 34)
            await sched.evaluate_all()
            assert xiaozhi.set_state_calls == []

            # Head pet at 21:34 resets the 15-min timer
            _emit(state, "dotty-1", "head_pet_started", {"firmware_ts_ms": 2090000}, clock[0])
            await let_consumer_settle()
            clock[0] = _ts(21, 48)
            await sched.evaluate_all()
            assert xiaozhi.set_state_calls == []

            # 15 min after head pet (21:49) -> returns to sleep
            clock[0] = _ts(21, 49)
            await sched.evaluate_all()
            assert xiaozhi.set_state_calls == [
                {"device_id": "dotty-1", "state": "sleep"}
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_firmware_reboot_mid_window_resleeps_immediately() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(22, 0)]
        sched = _make_scheduler(state, xiaozhi, clock, wake_idle_sec=900.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            _emit(state, "dotty-1", "state_changed", {"state": "sleep", "firmware_ts_ms": 900000}, clock[0])
            await let_consumer_settle()

            # Firmware reboots -> firmware_ts_ms resets to small number on idle emit
            clock[0] = _ts(22, 5)
            _emit(state, "dotty-1", "state_changed", {"state": "idle", "firmware_ts_ms": 3000}, clock[0])
            await let_consumer_settle()
            assert xiaozhi.set_state_calls == [
                {"device_id": "dotty-1", "state": "sleep"}
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_manual_resleep_clears_wake_override() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(21, 0)]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, wake_idle_sec=900.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            _emit(state, "dotty-1", "state_changed", {"state": "idle"}, clock[0])
            await let_consumer_settle()
            assert sched.is_woken_in_window("dotty-1") is True

            _emit(state, "dotty-1", "state_changed", {"state": "sleep"}, clock[0])
            await let_consumer_settle()
            assert sched.is_woken_in_window("dotty-1") is False
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_window_exit_wakes_silently_and_retries_on_failure() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi(set_state_result=False)
        clock = [_ts(14, 59)]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, retry_cooldown_sec=30.0)

        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

        # 15:00 nap ends -> first attempt fails, pending_wake stays latched
        clock[0] = _ts(15, 0)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == [
            {"device_id": "dotty-1", "state": "idle", "end_session": False}
        ]

        # Within retry cooldown (15:00:10) -> does not spam
        clock[0] = _ts(15, 0) + 10.0
        await sched.evaluate_all()
        assert len(xiaozhi.set_state_calls) == 1

        # After cooldown (15:00:35) with xiaozhi recovered -> succeeds
        xiaozhi.set_state_result = True
        clock[0] = _ts(15, 0) + 35.0
        await sched.evaluate_all()
        assert len(xiaozhi.set_state_calls) == 2
        assert xiaozhi.set_state_calls[-1] == {
            "device_id": "dotty-1", "state": "idle", "end_session": False
        }

        # Next tick after success does not re-dispatch
        clock[0] = _ts(15, 2)
        await sched.evaluate_all()
        assert len(xiaozhi.set_state_calls) == 2

    asyncio.run(go())


def test_target_keyed_cooldown_does_not_block_boundary_wake() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(14, 59) + 50.0]  # 14:59:50
        state.update_state("dotty-1", "state_changed", {"state": "idle"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, retry_cooldown_sec=30.0)

        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == [
            {"device_id": "dotty-1", "state": "sleep"}
        ]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])

        # 10 seconds later at 15:00:00 -> wake fires immediately despite sleep cooldown
        clock[0] = _ts(15, 0)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls[-1] == {
            "device_id": "dotty-1", "state": "idle", "end_session": False
        }

    asyncio.run(go())


def test_manual_daytime_sleep_is_not_auto_woken() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(10, 0)]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock)

        await sched.evaluate_all()
        clock[0] = _ts(10, 5)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

    asyncio.run(go())


def test_restart_across_window_boundary_wakes_only_scheduled_sleep() -> None:
    async def go() -> None:
        # Case 1: slept at 20:00, daemon restarts at 08:05 next morning -> wakes
        state1 = PerceptionState()
        state1.update_state("dotty-1", "state_changed", {"state": "sleep"}, _ts(20, 0, day=10))
        xiaozhi1 = FakeXiaozhi()
        clock1 = [_ts(8, 5, day=11)]
        sched1 = _make_scheduler(state1, xiaozhi1, clock1)
        await sched1.evaluate_all()
        assert xiaozhi1.set_state_calls == [
            {"device_id": "dotty-1", "state": "idle", "end_session": False}
        ]

        # Case 2: slept manually at 10:00, daemon restarts at 10:30 -> stays asleep
        state2 = PerceptionState()
        state2.update_state("dotty-1", "state_changed", {"state": "sleep"}, _ts(10, 0, day=11))
        xiaozhi2 = FakeXiaozhi()
        clock2 = [_ts(10, 30, day=11)]
        sched2 = _make_scheduler(state2, xiaozhi2, clock2)
        await sched2.evaluate_all()
        assert xiaozhi2.set_state_calls == []

        # Case 3: missing/zero last_state_change_t -> stays asleep (never epoch-woken)
        state3 = PerceptionState()
        state3.state["dotty-1"] = {"current_state": "sleep", "last_state_change_t": 0.0}
        xiaozhi3 = FakeXiaozhi()
        clock3 = [_ts(10, 30, day=11)]
        sched3 = _make_scheduler(state3, xiaozhi3, clock3)
        await sched3.evaluate_all()
        assert xiaozhi3.set_state_calls == []

    asyncio.run(go())


def test_ephemeral_devices_are_ignored() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(20, 30)]
        state.update_state("probe-smoke", "state_changed", {"state": "idle"}, clock[0])
        state.update_state("unknown", "state_changed", {"state": "idle"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

    asyncio.run(go())


def test_continuous_events_do_not_starve_periodic_tick() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(19, 59)]
        state.update_state("dotty-1", "state_changed", {"state": "idle"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, tick_sec=0.05)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            clock[0] = _ts(20, 0)
            # Flood sound_event faster than tick_sec (every 10ms for 100ms).
            for i in range(10):
                _emit(state, "dotty-1", "sound_event", {"direction": "left"}, clock[0] + i)
                await asyncio.sleep(0.01)
            assert xiaozhi.set_state_calls == [
                {"device_id": "dotty-1", "state": "sleep"}
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_reconnect_sleep_reemit_retries_pending_wake() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi(set_state_result=False)
        clock = [_ts(14, 59)]
        state.update_state("dotty-1", "state_changed", {"state": "sleep"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock, tick_sec=10.0, retry_cooldown_sec=30.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            # Nap ends at 15:00; initial wake fails (WS closed).
            clock[0] = _ts(15, 0)
            await sched.evaluate_all()
            assert len(xiaozhi.set_state_calls) == 1

            # 35s later WS reconnects and firmware re-emits state_changed("sleep").
            xiaozhi.set_state_result = True
            clock[0] = _ts(15, 0) + 35.0
            _emit(state, "dotty-1", "state_changed", {"state": "sleep"}, clock[0])
            await let_consumer_settle()
            assert len(xiaozhi.set_state_calls) == 2
            assert xiaozhi.set_state_calls[-1] == {
                "device_id": "dotty-1", "state": "idle", "end_session": False
            }
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_first_sleep_event_near_window_end_still_wakes_on_exit() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(14, 59) + 50.0]
        sched = _make_scheduler(state, xiaozhi, clock, tick_sec=10.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            # Device first appears in sleep 10s before nap ends (no intervening tick).
            _emit(state, "dotty-1", "state_changed", {"state": "sleep"}, clock[0])
            await let_consumer_settle()

            # Window exits at 15:00 -> wakes silently.
            clock[0] = _ts(15, 0)
            await sched.evaluate_all()
            assert xiaozhi.set_state_calls == [
                {"device_id": "dotty-1", "state": "idle", "end_session": False}
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_reboot_preceded_by_other_event_still_resleeps_immediately() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(22, 0)]
        sched = _make_scheduler(state, xiaozhi, clock, wake_idle_sec=900.0)
        task = asyncio.create_task(sched.run())
        try:
            await let_consumer_settle()
            _emit(state, "dotty-1", "state_changed", {"state": "sleep", "firmware_ts_ms": 900000}, clock[0])
            await let_consumer_settle()

            # Rebooted device emits chat_status before state_changed("idle").
            clock[0] = _ts(22, 5)
            _emit(state, "dotty-1", "chat_status", {"listening": False, "firmware_ts_ms": 2000}, clock[0])
            _emit(state, "dotty-1", "state_changed", {"state": "idle", "firmware_ts_ms": 2500}, clock[0])
            await let_consumer_settle()
            assert xiaozhi.set_state_calls == [
                {"device_id": "dotty-1", "state": "sleep"}
            ]
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_unknown_current_state_and_dance_active_defer_sleep() -> None:
    async def go() -> None:
        state = PerceptionState()
        xiaozhi = FakeXiaozhi()
        clock = [_ts(20, 30)]
        # Device has seen sound_event only, no current_state yet (KTD5).
        state.update_state("dotty-1", "sound_event", {"direction": "left"}, clock[0])
        sched = _make_scheduler(state, xiaozhi, clock)
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

        # Device reports idle but dance_active=True -> deferred.
        state.update_state("dotty-1", "state_changed", {"state": "idle"}, clock[0])
        state.update_state("dotty-1", "dance_started", {}, clock[0])
        await sched.evaluate_all()
        assert xiaozhi.set_state_calls == []

    asyncio.run(go())
