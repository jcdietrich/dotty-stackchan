"""Translate HAOS /data/options.json into runtime YAML (excluding secrets)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx
import yaml

from .config import BridgeConfig


def discover_supervisor_mqtt_host(supervisor_token: str | None) -> tuple[str, int] | None:
    """Query HAOS Supervisor /services/mqtt for host and port ONLY (never shared credentials)."""
    if not supervisor_token:
        return None
    try:
        resp = httpx.get(
            "http://supervisor/services/mqtt",
            headers={"Authorization": f"Bearer {supervisor_token}"},
            timeout=5.0,
        )
        if resp.status_code != 200:
            return None
        data = (resp.json() or {}).get("data") or {}
        host = str(data.get("host") or "").strip()
        port = int(data.get("port") or 1883)
        return (host, port) if host else None
    except Exception:
        return None


def translate_haos_options(
    options: dict[str, Any],
    *,
    supervisor_mqtt: tuple[str, int] | None = None,
) -> tuple[dict[str, Any], str]:
    """Build non-secret YAML dict plus secret mqtt_password to pass via MQTT_PASSWORD env."""
    mqtt_host = str(options.get("mqtt_host") or "").strip()
    raw_port = options.get("mqtt_port")
    mqtt_port = int(raw_port) if raw_port else None
    if not mqtt_host:
        if supervisor_mqtt:
            mqtt_host = supervisor_mqtt[0]
            if mqtt_port is None:
                mqtt_port = supervisor_mqtt[1]
        else:
            mqtt_host = "core-mosquitto"
    if mqtt_port is None:
        mqtt_port = 1883

    mqtt_password = str(options.get("mqtt_password") or "")

    cameras_out: list[dict[str, Any]] = []
    for raw_cam in options.get("cameras") or []:
        cam_entry: dict[str, Any] = {
            "camera_id": raw_cam["camera_id"],
            "camera_entity": raw_cam["camera_entity"],
            "preset_select_entity": raw_cam["preset_select_entity"],
            "privacy_switch_entity": raw_cam["privacy_switch_entity"],
        }
        for opt_key in (
            "motion_sensor_entity",
            "person_sensor_entity",
            "ptz_up_entity",
            "ptz_down_entity",
            "ptz_left_entity",
            "ptz_right_entity",
        ):
            val = str(raw_cam.get(opt_key) or "").strip()
            if val:
                cam_entry[opt_key] = val
        cameras_out.append(cam_entry)

    config_dict: dict[str, Any] = {
        "home_assistant": {},
        "mqtt": {
            "host": mqtt_host,
            "port": mqtt_port,
            "username": str(options.get("mqtt_username") or "camera_bridge"),
            "topic_prefix": str(options.get("mqtt_topic_prefix") or "jane/cameras"),
            "tls_enabled": bool(options.get("mqtt_tls_enabled", False)),
            "tls_verify": bool(options.get("mqtt_tls_verify", True)),
        },
        "kill_switch_entity": str(
            options.get("kill_switch_entity") or "input_boolean.jane_camera_pause"
        ),
        "ambient_enabled": bool(options.get("ambient_enabled", True)),
        "timing": {
            "settle_seconds": float(options.get("settle_seconds", 2.5)),
            "echo_suppression_seconds": float(options.get("echo_suppression_seconds", 15.0)),
            "motion_cooldown_seconds": float(options.get("motion_cooldown_seconds", 120.0)),
            "command_min_interval_seconds": float(
                options.get("command_min_interval_seconds", 3.0)
            ),
        },
        "cameras": cameras_out,
    }
    return config_dict, mqtt_password


def fetch_supervisor_addon_options(supervisor_token: str) -> dict[str, Any]:
    """Fetch add-on options via HAOS Supervisor API when /data/options.json is unreadable."""
    resp = httpx.get(
        "http://supervisor/addons/self/info",
        headers={"Authorization": f"Bearer {supervisor_token}"},
        timeout=5.0,
    )
    resp.raise_for_status()
    return dict(((resp.json() or {}).get("data") or {}).get("options") or {})


def write_runtime_config_from_haos(
    options_path: Path,
    out_yaml_path: Path,
) -> str:
    """Read /data/options.json (or Supervisor API fallback), write non-secret YAML, validate, return mqtt_password."""
    sup_token = os.environ.get("SUPERVISOR_TOKEN")
    try:
        options = json.loads(options_path.read_text(encoding="utf-8"))
    except (PermissionError, FileNotFoundError):
        if not sup_token:
            raise
        options = fetch_supervisor_addon_options(sup_token)
    sup_mqtt = (
        discover_supervisor_mqtt_host(sup_token)
        if not str(options.get("mqtt_host") or "").strip()
        else None
    )
    cfg_dict, mqtt_password = translate_haos_options(options, supervisor_mqtt=sup_mqtt)
    out_yaml_path.parent.mkdir(parents=True, exist_ok=True)
    out_yaml_path.write_text(yaml.safe_dump(cfg_dict, sort_keys=False), encoding="utf-8")

    # Validate merged config in memory (without writing secrets to disk)
    merged = dict(cfg_dict)
    merged["home_assistant"] = {
        "url": os.environ.get("HA_URL", "http://supervisor/core/api"),
        "token": os.environ.get("HA_TOKEN") or sup_token or "",
    }
    merged["mqtt"] = dict(cfg_dict["mqtt"])
    merged["mqtt"]["password"] = mqtt_password or os.environ.get("MQTT_PASSWORD", "")
    BridgeConfig.model_validate(merged)
    return mqtt_password
