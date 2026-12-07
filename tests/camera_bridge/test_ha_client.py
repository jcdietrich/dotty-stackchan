"""Tests for HAClient (REST) and HAStateTracker (WebSocket state & fail-closed guardrails)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

BRIDGE_ROOT = Path(__file__).resolve().parents[2] / "hassio" / "jane-camera-bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from camera_bridge.config import BridgeConfig  # noqa: E402
from camera_bridge.ha_client import HAClient, HAClientError  # noqa: E402
from camera_bridge.state_tracker import HAStateTracker  # noqa: E402


def _make_config() -> BridgeConfig:
    return BridgeConfig.model_validate(
        {
            "home_assistant": {
                "url": "http://192.168.1.50:8123/api",
                "token": "super-secret-ha-token",
            },
            "mqtt": {
                "host": "192.168.1.50",
                "username": "camera_bridge",
                "password": "mqtt-password",
            },
            "kill_switch_entity": "input_boolean.jane_camera_pause",
            "cameras": [
                {
                    "camera_id": "living_room",
                    "camera_entity": "camera.living_room_hd",
                    "preset_select_entity": "select.living_room_move_to_preset",
                    "privacy_switch_entity": "switch.living_room_privacy",
                    "motion_sensor_entity": "binary_sensor.living_room_motion",
                    "person_sensor_entity": "binary_sensor.living_room_person",
                    "ptz_left_entity": "button.living_room_move_left",
                    "ptz_up_entity": "button.living_room_move_up",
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


@pytest.mark.asyncio
async def test_ha_client_rest_calls_and_snapshot():
    requests_seen: list[tuple[str, str, dict | None, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else None
        requests_seen.append(
            (request.method, request.url.path, body, request.headers.get("authorization"))
        )
        if request.url.path == "/api/camera_proxy/camera.living_room_hd":
            return httpx.Response(200, content=b"\xff\xd8\xff\xe0jpegdata", headers={"content-type": "image/jpeg"})
        return httpx.Response(200, json=[])

    cfg = _make_config()
    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, base_url=cfg.home_assistant.url) as http:
        client = HAClient(cfg.home_assistant, timeout=5.0, http_client=http)
        await client.move_to_preset("select.living_room_move_to_preset", "desk")
        await client.nudge(cfg.cameras[0], "left")  # button/press
        await client.nudge(cfg.cameras[1], "up")  # fallback tapo_control/ptz
        jpeg = await client.fetch_snapshot("camera.living_room_hd")

    assert jpeg == b"\xff\xd8\xff\xe0jpegdata"
    assert requests_seen[0] == (
        "POST",
        "/api/services/select/select_option",
        {"entity_id": "select.living_room_move_to_preset", "option": "desk"},
        "Bearer super-secret-ha-token",
    )
    assert requests_seen[1] == (
        "POST",
        "/api/services/button/press",
        {"entity_id": "button.living_room_move_left"},
        "Bearer super-secret-ha-token",
    )
    assert requests_seen[2] == (
        "POST",
        "/api/services/tapo_control/ptz",
        {"entity_id": "camera.office_hd", "tilt": "UP"},
        "Bearer super-secret-ha-token",
    )


@pytest.mark.asyncio
async def test_ha_client_errors_do_not_leak_token_and_reject_corrupt_jpeg():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("camera.living_room_hd"):
            return httpx.Response(200, content=b"not-a-jpeg")
        return httpx.Response(500, text="server error")

    cfg = _make_config()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url=cfg.home_assistant.url
    ) as http:
        client = HAClient(cfg.home_assistant, timeout=5.0, http_client=http)
        with pytest.raises(HAClientError) as exc_info:
            await client.move_to_preset("select.living_room_move_to_preset", "desk")
        assert "super-secret-ha-token" not in str(exc_info.value)

        with pytest.raises(HAClientError, match="JPEG"):
            await client.fetch_snapshot("camera.living_room_hd")


@pytest.mark.asyncio
async def test_state_tracker_fail_closed_before_sync_and_on_disconnect():
    cfg = _make_config()
    state_events: list[str] = []
    motion_events: list[tuple[str, str]] = []

    async def on_state(camera_id: str) -> None:
        state_events.append(camera_id)

    async def on_motion(camera_id: str, kind: str) -> None:
        motion_events.append((camera_id, kind))

    tracker = HAStateTracker(cfg, on_state_change=on_state, on_motion_event=on_motion)

    # Before initial sync: fail-closed (online=False, guardrails blocked)
    snap0 = tracker.snapshot("living_room")
    assert snap0.online is False
    assert snap0.privacy_mode is True
    assert snap0.kill_switch is True

    # Apply initial HA states
    await tracker.apply_initial_states(
        [
            {"entity_id": "input_boolean.jane_camera_pause", "state": "off", "attributes": {}},
            {"entity_id": "camera.living_room_hd", "state": "idle", "attributes": {}},
            {"entity_id": "switch.living_room_privacy", "state": "off", "attributes": {}},
            {
                "entity_id": "select.living_room_move_to_preset",
                "state": "unknown",
                "attributes": {"options": ["desk", "door"]},
            },
            {"entity_id": "binary_sensor.living_room_motion", "state": "off", "attributes": {}},
        ]
    )
    snap1 = tracker.snapshot("living_room")
    assert snap1.online is True
    assert snap1.privacy_mode is False
    assert snap1.kill_switch is False
    # Presets MUST populate even when select.* starts in "unknown" state
    assert snap1.available_presets == ["desk", "door"]
    assert snap1.current_preset is None

    # Privacy mode turns on & preset select becomes unavailable -> cached presets preserved!
    await tracker.handle_state_changed(
        "switch.living_room_privacy",
        {"state": "off", "attributes": {}},
        {"state": "on", "attributes": {}},
    )
    await tracker.handle_state_changed(
        "select.living_room_move_to_preset",
        {"state": "desk", "attributes": {"options": ["desk", "door"]}},
        {"state": "unavailable", "attributes": {}},
    )
    snap2 = tracker.snapshot("living_room")
    assert snap2.privacy_mode is True
    assert snap2.available_presets == ["desk", "door"]

    # Motion off -> on fires callback; repeated on -> on does NOT
    await tracker.handle_state_changed(
        "binary_sensor.living_room_motion",
        {"state": "off", "attributes": {}},
        {"state": "on", "attributes": {}},
    )
    await tracker.handle_state_changed(
        "binary_sensor.living_room_motion",
        {"state": "on", "attributes": {}},
        {"state": "on", "attributes": {"friendly_name": "Motion"}},
    )
    assert motion_events == [("living_room", "motion")]

    # WebSocket disconnect -> immediately fail-closed & online=False, presets preserved
    await tracker.handle_disconnect()
    snap3 = tracker.snapshot("living_room")
    assert snap3.online is False
    assert snap3.privacy_mode is True
    assert snap3.kill_switch is True
    assert snap3.available_presets == ["desk", "door"]
