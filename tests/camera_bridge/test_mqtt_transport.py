"""Tests for MqttTransport: retain flags, retained-command drop, log redaction, TLS context, isolation."""

from __future__ import annotations

import json
import logging
import ssl
import sys
from pathlib import Path

import pytest

BRIDGE_ROOT = Path(__file__).resolve().parents[2] / "hassio" / "jane-camera-bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from camera_bridge.config import BridgeConfig  # noqa: E402
from camera_bridge.models import (  # noqa: E402
    CameraErrorPayload,
    CameraStatePayload,
    CameraStillPayload,
)
from camera_bridge.mqtt_transport import MqttTransport, build_tls_context  # noqa: E402


class FakeBrokerClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, bool]] = []

    async def publish(self, topic: str, payload: str, *, retain: bool = False, qos: int = 1) -> None:
        self.published.append((topic, payload, retain))


def _make_config(*, tls_enabled: bool = False) -> BridgeConfig:
    return BridgeConfig.model_validate(
        {
            "home_assistant": {"url": "http://127.0.0.1:8123/api", "token": "tok"},
            "mqtt": {
                "host": "127.0.0.1",
                "username": "camera_bridge",
                "password": "secret-mqtt-password",
                "tls_enabled": tls_enabled,
            },
            "kill_switch_entity": "input_boolean.jane_camera_pause",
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


@pytest.mark.asyncio
async def test_publish_retain_flags_and_no_image_in_logs(caplog):
    cfg = _make_config()
    broker = FakeBrokerClient()
    transport = MqttTransport(cfg.mqtt, on_command=None)
    transport.attach_client(broker)

    still = CameraStillPayload.from_jpeg(
        camera_id="living_room",
        trigger="on-demand",
        jpeg_bytes=b"\xff\xd8\xff\xe0super-private-photo-bytes",
        preset="desk",
        request_id="req-9",
    )
    err = CameraErrorPayload(
        camera_id="living_room",
        request_id="req-9",
        code="privacy_mode",
        message="Privacy active",
    )
    state = CameraStatePayload(
        camera_id="living_room",
        online=True,
        privacy_mode=False,
        kill_switch=False,
        busy=False,
        available_presets=["desk", "door"],
        current_preset="desk",
    )

    with caplog.at_level(logging.DEBUG, logger="camera_bridge.mqtt_transport"):
        await transport.publish_still(still)
        await transport.publish_error(err)
        await transport.publish_state(state)

    assert broker.published[0][0] == "jane/cameras/living_room/still"
    assert broker.published[0][2] is False  # R14: stills MUST be non-retained
    assert broker.published[1][0] == "jane/cameras/living_room/error"
    assert broker.published[1][2] is False
    assert broker.published[2][0] == "jane/cameras/living_room/state"
    assert broker.published[2][2] is True  # R11: state MUST be retained

    # Verify image_b64 and raw bytes never appear in logs
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert still.image_b64 not in all_logs
    assert "super-private-photo-bytes" not in all_logs


@pytest.mark.asyncio
async def test_inbound_retained_commands_dropped_and_valid_commands_dispatched():
    cfg = _make_config()
    received: list[tuple[str, bytes]] = []

    async def on_cmd(camera_id: str, payload: bytes) -> None:
        received.append((camera_id, payload))

    transport = MqttTransport(cfg.mqtt, on_command=on_cmd)

    # Retained command MUST be dropped (prevents replay on reconnect)
    await transport.handle_inbound_message(
        "jane/cameras/living_room/cmd",
        json.dumps({"action": "preset", "preset": "desk"}).encode(),
        retain=True,
    )
    await transport.drain_tasks()
    assert received == []

    # Non-retained commands for two cameras route cleanly and independently
    await transport.handle_inbound_message(
        "jane/cameras/living_room/cmd", b'{"action":"capture"}', retain=False
    )
    await transport.handle_inbound_message(
        "jane/cameras/office/cmd", b'{"action":"capture"}', retain=False
    )
    await transport.drain_tasks()
    assert [cid for cid, _ in received] == ["living_room", "office"]


def test_tls_context_defaults_to_strict_verification():
    cfg_plain = _make_config(tls_enabled=False)
    assert build_tls_context(cfg_plain.mqtt) is None

    cfg_tls = _make_config(tls_enabled=True)
    ctx = build_tls_context(cfg_tls.mqtt)
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.check_hostname is True
    assert ctx.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.asyncio
async def test_publish_errors_are_caught_without_leaking_image_or_crashing(caplog):
    class FailingBrokerClient:
        async def publish(self, topic: str, payload: str, *, retain: bool = False, qos: int = 1) -> None:
            raise ConnectionError("broker dropped")

    cfg = _make_config()
    transport = MqttTransport(cfg.mqtt, on_command=None)
    transport.attach_client(FailingBrokerClient())

    still = CameraStillPayload.from_jpeg(
        camera_id="living_room",
        trigger="on-demand",
        jpeg_bytes=b"\xff\xd8\xff\xe0secret-frame",
    )
    state = CameraStatePayload(
        camera_id="living_room", online=False, privacy_mode=True, kill_switch=True, busy=False
    )
    err = CameraErrorPayload(camera_id="living_room", code="ha_error", message="boom")

    with caplog.at_level(logging.WARNING, logger="camera_bridge.mqtt_transport"):
        await transport.publish_still(still)
        await transport.publish_state(state)
        await transport.publish_error(err)

    logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert still.image_b64 not in logs
    assert "ConnectionError" in logs
