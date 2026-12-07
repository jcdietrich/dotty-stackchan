"""Tests for camera_bridge configuration, allowlists, secrets, and MQTT payload models."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

BRIDGE_ROOT = Path(__file__).resolve().parents[2] / "hassio" / "jane-camera-bridge"
if str(BRIDGE_ROOT) not in sys.path:
    sys.path.insert(0, str(BRIDGE_ROOT))

from camera_bridge.config import BridgeConfig, load_config  # noqa: E402
from camera_bridge.models import (  # noqa: E402
    MAX_COMMAND_PAYLOAD_BYTES,
    CameraCommand,
    CameraErrorPayload,
    CameraStatePayload,
    CameraStillPayload,
    CommandParseError,
    parse_command_payload,
)


def _valid_raw_config() -> dict:
    return {
        "home_assistant": {
            "url": "http://192.168.1.50:8123",
            "token": "ha-secret-token",
        },
        "mqtt": {
            "host": "192.168.1.50",
            "port": 1883,
            "username": "camera_bridge",
            "password": "mqtt-secret-password",
            "tls_enabled": False,
        },
        "kill_switch_entity": "input_boolean.jane_camera_pause",
        "cameras": [
            {
                "camera_id": "living_room",
                "camera_entity": "camera.living_room_hd",
                "preset_select_entity": "select.living_room_move_to_preset",
                "privacy_switch_entity": "switch.living_room_privacy",
                "motion_sensor_entity": "binary_sensor.living_room_cell_motion_detection",
                "ptz_up_entity": "button.living_room_move_up",
                "ptz_down_entity": "button.living_room_move_down",
                "ptz_left_entity": "button.living_room_move_left",
                "ptz_right_entity": "button.living_room_move_right",
            },
            {
                "camera_id": "office",
                "camera_entity": "camera.office_hd",
                "preset_select_entity": "select.office_move_to_preset",
                "privacy_switch_entity": "switch.office_privacy",
                "person_sensor_entity": "binary_sensor.office_person_detection",
            },
        ],
    }


def test_valid_two_camera_config_and_defaults():
    cfg = BridgeConfig.model_validate(_valid_raw_config())
    assert cfg.home_assistant.url == "http://192.168.1.50:8123/api"
    assert cfg.home_assistant.ws_url == "ws://192.168.1.50:8123/api/websocket"
    assert [c.camera_id for c in cfg.cameras] == ["living_room", "office"]
    assert cfg.timing.settle_seconds == 2.5
    assert cfg.timing.echo_suppression_seconds == 15.0
    assert cfg.timing.motion_cooldown_seconds == 120.0
    assert cfg.timing.command_min_interval_seconds == 3.0
    assert cfg.timing.ha_timeout_seconds == 10.0
    assert cfg.ambient_enabled is True
    assert cfg.mqtt.tls_verify is True
    assert cfg.camera_by_id("living_room") is not None
    assert cfg.camera_by_id("unknown") is None


def test_secrets_are_redacted_in_repr_and_str():
    cfg = BridgeConfig.model_validate(_valid_raw_config())
    rendered = f"{cfg!r} {cfg}"
    assert "ha-secret-token" not in rendered
    assert "mqtt-secret-password" not in rendered
    assert cfg.home_assistant.token.get_secret_value() == "ha-secret-token"
    assert cfg.mqtt.password.get_secret_value() == "mqtt-secret-password"


def test_supervisor_env_and_mqtt_password_env(tmp_path, monkeypatch):
    raw = _valid_raw_config()
    raw["home_assistant"] = {}
    raw["mqtt"].pop("password")
    cfg_file = tmp_path / "config.yaml"
    import yaml

    cfg_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup-tok-123")
    monkeypatch.setenv("MQTT_PASSWORD", "env-mqtt-pass")

    cfg = load_config(cfg_file)
    assert cfg.home_assistant.url == "http://supervisor/core/api"
    assert cfg.home_assistant.ws_url == "ws://supervisor/core/websocket"
    assert cfg.home_assistant.token.get_secret_value() == "sup-tok-123"
    assert cfg.mqtt.password.get_secret_value() == "env-mqtt-pass"


def test_missing_mqtt_credentials_rejected():
    raw = _valid_raw_config()
    raw["mqtt"]["username"] = ""
    with pytest.raises(ValidationError):
        BridgeConfig.model_validate(raw)

    raw2 = _valid_raw_config()
    raw2["mqtt"]["password"] = ""
    with pytest.raises(ValidationError):
        BridgeConfig.model_validate(raw2)


def test_plaintext_remote_mqtt_host_rejected_unless_allowed():
    raw = _valid_raw_config()
    raw["mqtt"]["host"] = "broker.example.com"
    raw["mqtt"]["tls_enabled"] = False
    with pytest.raises(ValidationError, match="plaintext"):
        BridgeConfig.model_validate(raw)

    raw["mqtt"]["allow_plaintext_remote"] = True
    cfg = BridgeConfig.model_validate(raw)
    assert cfg.mqtt.host == "broker.example.com"

    # Local/HAOS hostnames and RFC1918/loopback IPs are allowed without TLS
    for local_host in ("core-mosquitto", "localhost", "127.0.0.1", "10.0.0.5", "192.168.1.50"):
        raw_local = _valid_raw_config()
        raw_local["mqtt"]["host"] = local_host
        assert BridgeConfig.model_validate(raw_local).mqtt.host == local_host


def test_duplicate_or_wildcard_camera_id_rejected():
    raw = _valid_raw_config()
    raw["cameras"][1]["camera_id"] = "living_room"
    with pytest.raises(ValidationError, match="duplicate"):
        BridgeConfig.model_validate(raw)

    for bad_id in ("living/room", "living+room", "living#room", "bad room", "", "living_room\n"):
        raw_bad = _valid_raw_config()
        raw_bad["cameras"][0]["camera_id"] = bad_id
        with pytest.raises(ValidationError):
            BridgeConfig.model_validate(raw_bad)

    raw_slash = _valid_raw_config()
    raw_slash["mqtt"]["topic_prefix"] = "/"
    with pytest.raises(ValidationError):
        BridgeConfig.model_validate(raw_slash)


def test_parse_command_payload_valid_and_invalid():
    cmd = parse_command_payload(
        json.dumps({"action": "preset", "preset": "desk", "request_id": "req-123"}).encode()
    )
    assert cmd == CameraCommand(action="preset", preset="desk", direction=None, request_id="req-123")

    cmd_nudge = parse_command_payload(
        json.dumps({"action": "nudge", "direction": "LEFT"}).encode()
    )
    assert cmd_nudge.action == "nudge"
    assert cmd_nudge.direction == "left"

    cmd_cap = parse_command_payload(json.dumps({"action": "capture"}).encode())
    assert cmd_cap.action == "capture"

    # Invalid cases
    for bad in (
        b"not-json",
        b"[]",
        json.dumps({"action": "reboot"}).encode(),
        json.dumps({"action": "preset"}).encode(),
        json.dumps({"action": "nudge", "direction": "diagonal"}).encode(),
        json.dumps({"action": "capture", "request_id": "x" * 65}).encode(),
        json.dumps({"action": "capture", "request_id": "bad/id"}).encode(),
        json.dumps({"action": "capture", "request_id": "req-1\n"}).encode(),
        b" " * (MAX_COMMAND_PAYLOAD_BYTES + 1),
    ):
        with pytest.raises(CommandParseError):
            parse_command_payload(bad)


def test_still_state_and_error_payload_serialization():
    jpeg = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
    still = CameraStillPayload.from_jpeg(
        camera_id="living_room",
        trigger="post-move",
        jpeg_bytes=jpeg,
        preset="desk",
        request_id="req-1",
    )
    parsed = json.loads(still.to_json())
    assert parsed["camera_id"] == "living_room"
    assert parsed["trigger"] == "post-move"
    assert parsed["preset"] == "desk"
    assert parsed["request_id"] == "req-1"
    assert parsed["content_type"] == "image/jpeg"
    assert base64.b64decode(parsed["image_b64"]) == jpeg
    # Safe log metadata must never include base64 image data
    log_meta = still.log_summary()
    assert "image_b64" not in log_meta
    assert log_meta["size_bytes"] == len(jpeg)

    state = CameraStatePayload(
        camera_id="living_room",
        online=True,
        privacy_mode=False,
        kill_switch=False,
        busy=False,
        available_presets=["desk", "door"],
        current_preset="desk",
    )
    assert json.loads(state.to_json())["available_presets"] == ["desk", "door"]

    err = CameraErrorPayload(
        camera_id="living_room",
        request_id="req-1",
        code="privacy_mode",
        message="Camera is in privacy mode",
    )
    assert json.loads(err.to_json())["code"] == "privacy_mode"
