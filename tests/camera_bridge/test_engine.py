"""Tests for CameraEngine: guardrails, settle-and-capture, echo suppression, rate limit, serialization."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

BRIDGE_ROOT = Path(__file__).resolve().parents[2] / "hassio" / "jane-camera-bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from camera_bridge.config import BridgeConfig  # noqa: E402
from camera_bridge.engine import CameraEngine  # noqa: E402
from camera_bridge.ha_client import HAClientError  # noqa: E402
from camera_bridge.models import CameraErrorPayload, CameraStillPayload  # noqa: E402
from camera_bridge.state_tracker import HAStateTracker  # noqa: E402


class FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        await asyncio.sleep(0)


class FakeHAClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.fail_next: str | None = None
        self.move_delay: float = 0.0
        self.on_move_started: asyncio.Event | None = None
        self.allow_move_finish: asyncio.Event | None = None

    async def move_to_preset(self, select_entity: str, preset: str) -> None:
        self.calls.append(("preset", select_entity, preset))
        if self.on_move_started:
            self.on_move_started.set()
        if self.allow_move_finish:
            await self.allow_move_finish.wait()
        if self.fail_next == "preset":
            self.fail_next = None
            raise HAClientError("preset failed")

    async def nudge(self, camera_cfg, direction: str) -> None:
        self.calls.append(("nudge", camera_cfg.camera_id, direction))
        if self.fail_next == "nudge":
            self.fail_next = None
            raise HAClientError("nudge failed")

    async def fetch_snapshot(self, camera_entity: str) -> bytes:
        self.calls.append(("snapshot", camera_entity, None))
        if self.fail_next == "snapshot":
            self.fail_next = None
            raise HAClientError("snapshot failed")
        return b"\xff\xd8\xff\xe0test-jpeg"


def _make_config(min_interval: float = 3.0) -> BridgeConfig:
    return BridgeConfig.model_validate(
        {
            "home_assistant": {"url": "http://127.0.0.1:8123/api", "token": "tok"},
            "mqtt": {"host": "127.0.0.1", "username": "bridge", "password": "pw"},
            "kill_switch_entity": "input_boolean.jane_camera_pause",
            "timing": {
                "settle_seconds": 2.5,
                "echo_suppression_seconds": 15.0,
                "command_min_interval_seconds": min_interval,
            },
            "cameras": [
                {
                    "camera_id": "living_room",
                    "camera_entity": "camera.living_room_hd",
                    "preset_select_entity": "select.living_room_move_to_preset",
                    "privacy_switch_entity": "switch.living_room_privacy",
                },
                {
                    "camera_id": "office",
                    "camera_entity": "camera.office_hd",
                    "preset_select_entity": "select.office_move_to_preset",
                    "privacy_switch_entity": "switch.office_privacy",
                },
            ],
        }
    )


async def _init_online(tracker: HAStateTracker, *, living_privacy: str = "off", kill: str = "off") -> None:
    await tracker.apply_initial_states(
        [
            {"entity_id": "input_boolean.jane_camera_pause", "state": kill, "attributes": {}},
            {"entity_id": "camera.living_room_hd", "state": "idle", "attributes": {}},
            {"entity_id": "switch.living_room_privacy", "state": living_privacy, "attributes": {}},
            {
                "entity_id": "select.living_room_move_to_preset",
                "state": "unavailable" if living_privacy == "on" else "door",
                "attributes": {} if living_privacy == "on" else {"options": ["desk", "door"]},
            },
            {"entity_id": "camera.office_hd", "state": "idle", "attributes": {}},
            {"entity_id": "switch.office_privacy", "state": "off", "attributes": {}},
            {
                "entity_id": "select.office_move_to_preset",
                "state": "window",
                "attributes": {"options": ["window", "bookshelf"]},
            },
        ]
    )


@pytest.mark.asyncio
async def test_preset_and_nudge_settle_capture_and_echo_window():
    """Covers F1 / AE1: preset and nudge move, wait settle_seconds, publish post-move still, set echo window."""
    cfg = _make_config()
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    clock = FakeClock(100.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )

    await engine.handle_raw_command(
        "living_room",
        json.dumps({"action": "preset", "preset": "desk", "request_id": "r1"}).encode(),
    )
    assert not errors
    assert len(stills) == 1
    assert stills[0].trigger == "post-move"
    assert stills[0].request_id == "r1"
    assert stills[0].camera_id == "living_room"
    assert clock.sleeps == [2.5]
    assert engine.is_echo_suppressed("living_room") is True
    assert engine.is_echo_suppressed("office") is False
    assert tracker.snapshot("living_room").busy is False

    # Advance past rate limit & echo window, test nudge
    clock.now += 20.0
    assert engine.is_echo_suppressed("living_room") is False
    await engine.handle_raw_command(
        "living_room",
        json.dumps({"action": "nudge", "direction": "left", "request_id": "r2"}).encode(),
    )
    assert len(stills) == 2
    assert stills[1].trigger == "post-move"
    assert ("nudge", "living_room", "left") in ha.calls


@pytest.mark.asyncio
async def test_on_demand_capture_skips_ptz_and_echo_window():
    """Covers F2: capture publishes on-demand still without moving or setting echo window."""
    cfg = _make_config()
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    clock = FakeClock(100.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )
    await engine.handle_raw_command("living_room", json.dumps({"action": "capture"}).encode())
    assert not errors
    assert len(stills) == 1
    assert stills[0].trigger == "on-demand"
    assert clock.sleeps == []
    assert engine.is_echo_suppressed("living_room") is False


@pytest.mark.asyncio
async def test_cold_boot_privacy_mode_and_kill_switch_block_commands():
    """Covers AE2 & AE3: privacy mode (even cold-boot with empty presets) and kill switch block all commands."""
    cfg = _make_config()
    tracker = HAStateTracker(cfg)
    await _init_online(tracker, living_privacy="on", kill="off")
    ha = FakeHAClient()
    clock = FakeClock(100.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )
    # Cold-boot privacy mode: preset command must report privacy_mode, NOT invalid_command
    await engine.handle_raw_command(
        "living_room", json.dumps({"action": "preset", "preset": "desk", "request_id": "p1"}).encode()
    )
    assert not stills
    assert not ha.calls
    assert errors[-1].code == "privacy_mode"
    assert errors[-1].request_id == "p1"

    # Kill switch blocks both positioning and on-demand capture
    await _init_online(tracker, living_privacy="off", kill="on")
    await engine.handle_raw_command(
        "living_room", json.dumps({"action": "capture", "request_id": "k1"}).encode()
    )
    assert errors[-1].code == "kill_switch"
    assert errors[-1].request_id == "k1"
    assert not ha.calls


@pytest.mark.asyncio
async def test_allowlist_rate_limit_and_ha_error():
    cfg = _make_config(min_interval=5.0)
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    clock = FakeClock(100.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )

    # Unallowlisted camera_id is dropped silently (no error-topic reflection)
    await engine.handle_raw_command("rogue_cam", json.dumps({"action": "capture"}).encode())
    assert not errors
    assert not ha.calls

    # Unknown preset -> invalid_command
    await engine.handle_raw_command(
        "living_room", json.dumps({"action": "preset", "preset": "nonexistent"}).encode()
    )
    assert errors[-1].code == "invalid_command"

    # Rate limit on rapid valid captures
    await engine.handle_raw_command("living_room", json.dumps({"action": "capture"}).encode())
    assert len(stills) == 1
    clock.now += 1.0
    await engine.handle_raw_command("living_room", json.dumps({"action": "capture"}).encode())
    assert errors[-1].code == "rate_limited"

    # HA failure -> ha_error and busy reset to False
    clock.now += 10.0
    ha.fail_next = "snapshot"
    await engine.handle_raw_command("living_room", json.dumps({"action": "capture"}).encode())
    assert errors[-1].code == "ha_error"
    assert tracker.snapshot("living_room").busy is False


@pytest.mark.asyncio
async def test_per_camera_serialization_and_cross_camera_concurrency():
    """Covers R16: same-camera commands serialize; different cameras run concurrently."""
    cfg = _make_config(min_interval=0.0)
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    ha.on_move_started = asyncio.Event()
    ha.allow_move_finish = asyncio.Event()
    clock = FakeClock(100.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )

    t1 = asyncio.create_task(
        engine.handle_raw_command(
            "living_room", json.dumps({"action": "preset", "preset": "desk", "request_id": "t1"}).encode()
        )
    )
    await ha.on_move_started.wait()

    # While living_room is mid-move, office capture completes immediately!
    await engine.handle_raw_command(
        "office", json.dumps({"action": "capture", "request_id": "off1"}).encode()
    )
    assert [s.request_id for s in stills] == ["off1"]

    # Second command to living_room waits for t1's lock rather than interleaving
    t2 = asyncio.create_task(
        engine.handle_raw_command(
            "living_room", json.dumps({"action": "capture", "request_id": "t2"}).encode()
        )
    )
    await asyncio.sleep(0)
    assert len(stills) == 1  # t2 hasn't jumped ahead of t1

    ha.allow_move_finish.set()
    await asyncio.gather(t1, t2)
    assert [s.request_id for s in stills] == ["off1", "t1", "t2"]
    assert not errors
