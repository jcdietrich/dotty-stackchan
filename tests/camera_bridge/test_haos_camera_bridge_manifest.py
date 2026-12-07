"""Manifest, options-translation, shell-syntax, and Dotty-independence tests for jane-camera-bridge."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "hassio" / "jane-camera-bridge"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from camera_bridge.haos_options import translate_haos_options, write_runtime_config_from_haos  # noqa: E402


def test_haos_manifest_contract():
    cfg = yaml.safe_load((APP_DIR / "config.yaml").read_text(encoding="utf-8"))

    assert cfg["slug"] == "jane_camera_bridge"
    assert cfg["slug"] != "dotty"
    assert set(cfg["arch"]) == {"aarch64", "amd64"}
    assert cfg["init"] is False
    assert cfg["homeassistant_api"] is True
    assert cfg["hassio_api"] is True
    assert "mqtt:want" in cfg["services"]

    # Every option has a matching schema entry and mqtt_password is masked with password?
    assert set(cfg["options"].keys()) == set(cfg["schema"].keys())
    assert cfg["schema"]["mqtt_password"] == "password?"


def test_dockerfile_non_root_and_run_script_syntax():
    dockerfile = (APP_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "USER bridge" in dockerfile
    assert "ARG PYTHON_IMAGE=" in dockerfile
    assert "ARG BUILD_FROM" not in dockerfile

    run_script = APP_DIR / "rootfs" / "usr" / "bin" / "run-camera-bridge.sh"
    assert run_script.is_file()
    res = subprocess.run(["bash", "-n", str(run_script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"bash -n failed: {res.stderr}"


def test_haos_options_translation_two_cameras_and_no_secret_in_yaml(tmp_path, monkeypatch):
    options = {
        "mqtt_host": "",
        "mqtt_port": 1883,
        "mqtt_username": "camera_bridge",
        "mqtt_password": "top-secret-mqtt-pass",
        "mqtt_topic_prefix": "jane/cameras",
        "mqtt_tls_enabled": False,
        "mqtt_tls_verify": True,
        "kill_switch_entity": "input_boolean.jane_camera_pause",
        "ambient_enabled": True,
        "settle_seconds": 2.5,
        "echo_suppression_seconds": 15.0,
        "motion_cooldown_seconds": 120.0,
        "command_min_interval_seconds": 3.0,
        "cameras": [
            {
                "camera_id": "living_room",
                "camera_entity": "camera.living_room_hd",
                "preset_select_entity": "select.living_room_move_to_preset",
                "privacy_switch_entity": "switch.living_room_privacy",
                "motion_sensor_entity": "binary_sensor.living_room_cell_motion_detection",
                "person_sensor_entity": "",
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
                "motion_sensor_entity": "binary_sensor.office_cell_motion_detection",
                "person_sensor_entity": "",
            },
        ],
    }
    opts_path = tmp_path / "options.json"
    out_yaml = tmp_path / "camera-bridge.yaml"
    opts_path.write_text(json.dumps(options), encoding="utf-8")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "fake-supervisor-token")

    returned_pw = write_runtime_config_from_haos(opts_path, out_yaml)
    assert returned_pw == "top-secret-mqtt-pass"

    yaml_text = out_yaml.read_text(encoding="utf-8")
    assert "top-secret-mqtt-pass" not in yaml_text
    assert "fake-supervisor-token" not in yaml_text

    parsed = yaml.safe_load(yaml_text)
    assert [c["camera_id"] for c in parsed["cameras"]] == ["living_room", "office"]
    assert parsed["mqtt"]["host"] == "core-mosquitto"


def test_haos_options_preserves_explicit_tls_port_with_supervisor_host():
    options = {
        "mqtt_host": "",
        "mqtt_port": 8883,
        "mqtt_username": "camera_bridge",
        "mqtt_password": "pw",
        "mqtt_tls_enabled": True,
        "cameras": [
            {
                "camera_id": "living_room",
                "camera_entity": "camera.living_room_hd",
                "preset_select_entity": "select.living_room_move_to_preset",
                "privacy_switch_entity": "switch.living_room_privacy",
            }
        ],
    }
    cfg_dict, _ = translate_haos_options(options, supervisor_mqtt=("core-mosquitto", 1883))
    assert cfg_dict["mqtt"]["host"] == "core-mosquitto"
    assert cfg_dict["mqtt"]["port"] == 8883
    assert cfg_dict["mqtt"]["tls_enabled"] is True


def test_camera_bridge_has_zero_dotty_imports():
    forbidden = {"dotty_behaviour", "bridge", "custom_providers", "xiaozhi"}
    pkg_dir = APP_DIR / "camera_bridge"
    for py_file in pkg_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{py_file} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{py_file} imports {node.module}"
