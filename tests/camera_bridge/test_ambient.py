"""Tests for MotionStillConsumer: motion/person cooldown, echo suppression, guardrails, multi-camera."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BRIDGE_ROOT = Path(__file__).resolve().parents[2] / "hassio" / "jane-camera-bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from camera_bridge.ambient import MotionStillConsumer  # noqa: E402
from camera_bridge.config import BridgeConfig  # noqa: E402
from camera_bridge.engine import CameraEngine  # noqa: E402
from camera_bridge.models import CameraErrorPayload, CameraStillPayload  # noqa: E402
from camera_bridge.state_tracker import HAStateTracker  # noqa: E402
from tests.camera_bridge.test_engine import FakeClock, FakeHAClient, _init_online  # noqa: E402


def _make_config(*, ambient_enabled: bool = True) -> BridgeConfig:
    return BridgeConfig.model_validate(
        {
            "home_assistant": {"url": "http://127.0.0.1:8123/api", "token": "tok"},
            "mqtt": {"host": "127.0.0.1", "username": "bridge", "password": "pw"},
            "kill_switch_entity": "input_boolean.jane_camera_pause",
            "ambient_enabled": ambient_enabled,
            "timing": {
                "settle_seconds": 2.5,
                "echo_suppression_seconds": 15.0,
                "motion_cooldown_seconds": 120.0,
                "command_min_interval_seconds": 0.0,
            },
            "cameras": [
                {
                    "camera_id": "living_room",
                    "camera_entity": "camera.living_room_hd",
                    "preset_select_entity": "select.living_room_move_to_preset",
                    "privacy_switch_entity": "switch.living_room_privacy",
                    "motion_sensor_entity": "binary_sensor.living_room_motion",
                    "person_sensor_entity": "binary_sensor.living_room_person",
                },
                {
                    "camera_id": "office",
                    "camera_entity": "camera.office_hd",
                    "preset_select_entity": "select.office_move_to_preset",
                    "privacy_switch_entity": "switch.office_privacy",
                    "motion_sensor_entity": "binary_sensor.office_motion",
                },
            ],
        }
    )


@pytest.mark.asyncio
async def test_ambient_motion_cooldown_and_multi_camera_isolation():
    """Covers F3 / AE4 / AE5: throttled motion/person stills, per-camera cooldown isolation."""
    cfg = _make_config()
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    clock = FakeClock(500.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )
    consumer = MotionStillConsumer(
        cfg, tracker, engine, ha, publish_still=pub_still, clock=clock
    )

    # First person event -> publishes one still
    await consumer.handle_motion_event("living_room", "person")
    assert len(stills) == 1
    assert stills[0].trigger == "person"
    assert stills[0].request_id is None
    assert stills[0].preset == "door"

    # Simultaneous motion event inside cooldown -> suppressed (dedupes person + motion)
    clock.now += 5.0
    await consumer.handle_motion_event("living_room", "motion")
    assert len(stills) == 1

    # Different camera (office) is NOT blocked by living_room cooldown
    await consumer.handle_motion_event("office", "motion")
    assert len(stills) == 2
    assert stills[1].camera_id == "office"
    assert stills[1].trigger == "motion"

    # After 120s cooldown, living_room publishes again
    clock.now += 120.0
    await consumer.handle_motion_event("living_room", "motion")
    assert len(stills) == 3
    assert not errors


@pytest.mark.asyncio
async def test_ambient_suppressed_by_post_move_echo_privacy_and_kill_switch():
    """Covers AE1 / R10 / AE2 / AE3: echo suppression, privacy mode, and kill switch drop motion silently."""
    cfg = _make_config()
    tracker = HAStateTracker(cfg)
    await _init_online(tracker)
    ha = FakeHAClient()
    clock = FakeClock(500.0)
    stills: list[CameraStillPayload] = []
    errors: list[CameraErrorPayload] = []

    async def pub_still(s: CameraStillPayload) -> None:
        stills.append(s)

    async def pub_err(e: CameraErrorPayload) -> None:
        errors.append(e)

    engine = CameraEngine(
        cfg, tracker, ha, publish_still=pub_still, publish_error=pub_err, clock=clock, sleep=clock.sleep
    )
    consumer = MotionStillConsumer(
        cfg, tracker, engine, ha, publish_still=pub_still, clock=clock
    )

    # Jane moves living_room -> opens echo window
    await engine.handle_raw_command(
        "living_room", json.dumps({"action": "preset", "preset": "desk"}).encode()
    )
    assert len(stills) == 1
    assert stills[0].trigger == "post-move"

    # Motion event 5s later (inside 15s echo window) -> suppressed!
    clock.now += 5.0
    await consumer.handle_motion_event("living_room", "motion")
    assert len(stills) == 1

    # After echo window expires, privacy mode still blocks silently (no errors emitted!)
    clock.now += 20.0
    await _init_online(tracker, living_privacy="on", kill="off")
    await consumer.handle_motion_event("living_room", "motion")
    assert len(stills) == 1
    assert not errors

    # Kill switch blocks silently too
    await _init_online(tracker, living_privacy="off", kill="on")
    await consumer.handle_motion_event("living_room", "motion")
    assert len(stills) == 1
    assert not errors
