"""Configuration schema and loader for camera_bridge."""

from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

CAMERA_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
LOCAL_MQTT_HOSTNAMES = {"localhost", "core-mosquitto", "mosquitto"}


def _is_trusted_local_host(host: str) -> bool:
    lowered = host.strip().lower()
    if lowered in LOCAL_MQTT_HOSTNAMES or lowered.endswith(".local") or lowered.endswith(".lan"):
        return True
    try:
        ip = ipaddress.ip_address(lowered)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


class HomeAssistantConfig(BaseModel):
    url: str = "http://supervisor/core/api"
    ws_url: str | None = None
    token: SecretStr

    @field_validator("url")
    @classmethod
    def _clean_url(cls, v: str) -> str:
        cleaned = v.strip().rstrip("/")
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("home_assistant.url must start with http:// or https://")
        if not cleaned.endswith("/api"):
            cleaned = f"{cleaned}/api"
        return cleaned

    @field_validator("token")
    @classmethod
    def _non_empty_token(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().strip():
            raise ValueError("home_assistant.token must not be empty")
        return v

    @model_validator(mode="after")
    def _derive_ws_url(self) -> HomeAssistantConfig:
        if self.ws_url:
            self.ws_url = self.ws_url.strip().rstrip("/")
            return self
        if self.url == "http://supervisor/core/api":
            self.ws_url = "ws://supervisor/core/websocket"
        elif self.url.startswith("https://"):
            base = self.url.removesuffix("/api")
            self.ws_url = "wss://" + base.removeprefix("https://") + "/api/websocket"
        else:
            base = self.url.removesuffix("/api")
            self.ws_url = "ws://" + base.removeprefix("http://") + "/api/websocket"
        return self


class MqttConfig(BaseModel):
    host: str = "core-mosquitto"
    port: int = Field(default=1883, ge=1, le=65535)
    username: str
    password: SecretStr
    topic_prefix: str = "jane/cameras"
    tls_enabled: bool = False
    tls_verify: bool = True
    ca_cert: str | None = None
    allow_plaintext_remote: bool = False

    @field_validator("host", "username", "topic_prefix")
    @classmethod
    def _non_empty_str(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("value must not be empty")
        return cleaned

    @field_validator("topic_prefix")
    @classmethod
    def _clean_prefix(cls, v: str) -> str:
        cleaned = v.strip().strip("/")
        if not cleaned:
            raise ValueError("topic_prefix must not be empty")
        if "+" in cleaned or "#" in cleaned:
            raise ValueError("topic_prefix must not contain MQTT wildcards")
        return cleaned

    @field_validator("password")
    @classmethod
    def _non_empty_password(cls, v: SecretStr) -> SecretStr:
        if not v.get_secret_value().strip():
            raise ValueError("mqtt.password must not be empty")
        return v

    @model_validator(mode="after")
    def _check_transport_boundary(self) -> MqttConfig:
        if not self.tls_enabled and not self.allow_plaintext_remote:
            if not _is_trusted_local_host(self.host):
                raise ValueError(
                    f"Refusing plaintext MQTT connection to non-local host {self.host!r}; "
                    "enable tls_enabled or set allow_plaintext_remote=true"
                )
        return self


class TimingConfig(BaseModel):
    settle_seconds: float = Field(default=2.5, ge=0.0, le=30.0)
    echo_suppression_seconds: float = Field(default=15.0, ge=0.0, le=300.0)
    motion_cooldown_seconds: float = Field(default=120.0, ge=0.0, le=3600.0)
    command_min_interval_seconds: float = Field(default=3.0, ge=0.0, le=300.0)
    ha_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)


class CameraConfig(BaseModel):
    camera_id: str
    camera_entity: str
    preset_select_entity: str
    privacy_switch_entity: str
    motion_sensor_entity: str | None = None
    person_sensor_entity: str | None = None
    ptz_up_entity: str | None = None
    ptz_down_entity: str | None = None
    ptz_left_entity: str | None = None
    ptz_right_entity: str | None = None
    allowed_presets: list[str] | None = None

    @field_validator("camera_id")
    @classmethod
    def _validate_camera_id(cls, v: str) -> str:
        if not CAMERA_ID_RE.match(v):
            raise ValueError(
                f"Invalid camera_id {v!r}: must match {CAMERA_ID_RE.pattern} (no wildcards or spaces)"
            )
        return v

    def ptz_button_for(self, direction: str) -> str | None:
        return {
            "up": self.ptz_up_entity,
            "down": self.ptz_down_entity,
            "left": self.ptz_left_entity,
            "right": self.ptz_right_entity,
        }.get(direction)


class BridgeConfig(BaseModel):
    home_assistant: HomeAssistantConfig
    mqtt: MqttConfig
    kill_switch_entity: str
    cameras: list[CameraConfig] = Field(min_length=1)
    timing: TimingConfig = Field(default_factory=TimingConfig)
    ambient_enabled: bool = True

    @field_validator("kill_switch_entity")
    @classmethod
    def _non_empty_kill_switch(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("kill_switch_entity must not be empty")
        return cleaned

    @model_validator(mode="after")
    def _unique_camera_ids(self) -> BridgeConfig:
        seen: set[str] = set()
        for cam in self.cameras:
            if cam.camera_id in seen:
                raise ValueError(f"duplicate camera_id: {cam.camera_id!r}")
            seen.add(cam.camera_id)
        return self

    def camera_by_id(self, camera_id: str) -> CameraConfig | None:
        for cam in self.cameras:
            if cam.camera_id == camera_id:
                return cam
        return None


def load_config(path: str | Path) -> BridgeConfig:
    """Load YAML config and merge standard environment variable overrides."""
    raw: dict[str, Any] = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}

    ha_section = dict(raw.get("home_assistant") or {})
    if not ha_section.get("token"):
        env_token = os.environ.get("HA_TOKEN") or os.environ.get("SUPERVISOR_TOKEN")
        if env_token:
            ha_section["token"] = env_token
    if not ha_section.get("url"):
        env_url = os.environ.get("HA_URL")
        if env_url:
            ha_section["url"] = env_url
        elif os.environ.get("SUPERVISOR_TOKEN"):
            ha_section["url"] = "http://supervisor/core/api"
    raw["home_assistant"] = ha_section

    mqtt_section = dict(raw.get("mqtt") or {})
    if not mqtt_section.get("password") and os.environ.get("MQTT_PASSWORD"):
        mqtt_section["password"] = os.environ["MQTT_PASSWORD"]
    if not mqtt_section.get("username") and os.environ.get("MQTT_USERNAME"):
        mqtt_section["username"] = os.environ["MQTT_USERNAME"]
    if not mqtt_section.get("host") and os.environ.get("MQTT_HOST"):
        mqtt_section["host"] = os.environ["MQTT_HOST"]
    raw["mqtt"] = mqtt_section

    return BridgeConfig.model_validate(raw)
