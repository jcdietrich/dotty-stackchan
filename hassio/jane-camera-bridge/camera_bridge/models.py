"""Typed MQTT command, still, state, and error models for camera_bridge."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_COMMAND_PAYLOAD_BYTES = 4096
MAX_REQUEST_ID_LEN = 64
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z")

CommandAction = Literal["preset", "nudge", "capture"]
NudgeDirection = Literal["up", "down", "left", "right"]
StillTrigger = Literal["on-demand", "post-move", "motion", "person"]
ErrorCode = Literal[
    "privacy_mode",
    "kill_switch",
    "rate_limited",
    "invalid_command",
    "camera_offline",
    "ha_error",
]


class CommandParseError(ValueError):
    """Raised when an inbound MQTT command payload fails validation."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class CameraCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: CommandAction
    preset: str | None = None
    direction: NudgeDirection | None = None
    request_id: str | None = None


def parse_command_payload(raw: bytes | str) -> CameraCommand:
    """Validate and parse an inbound MQTT JSON command payload."""
    raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(raw_bytes) > MAX_COMMAND_PAYLOAD_BYTES:
        raise CommandParseError(
            f"Command payload exceeds {MAX_COMMAND_PAYLOAD_BYTES} bytes"
        )
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CommandParseError(f"Invalid JSON payload: {exc}") from exc

    if not isinstance(data, dict):
        raise CommandParseError("Command payload must be a JSON object")

    action = data.get("action")
    if action not in ("preset", "nudge", "capture"):
        raise CommandParseError(f"Unsupported action: {action!r}")

    request_id = data.get("request_id")
    if request_id is not None:
        if not isinstance(request_id, str) or not REQUEST_ID_RE.match(request_id):
            raise CommandParseError(
                "request_id must be 1-64 characters matching [A-Za-z0-9._-]"
            )

    preset: str | None = None
    direction: NudgeDirection | None = None

    if action == "preset":
        raw_preset = data.get("preset")
        if not isinstance(raw_preset, str) or not raw_preset.strip():
            raise CommandParseError("preset action requires a non-empty 'preset' string")
        preset = raw_preset.strip()
    elif action == "nudge":
        raw_dir = data.get("direction")
        if not isinstance(raw_dir, str) or raw_dir.lower() not in ("up", "down", "left", "right"):
            raise CommandParseError(
                "nudge action requires 'direction' in {up, down, left, right}"
            )
        direction = raw_dir.lower()  # type: ignore[assignment]

    return CameraCommand(
        action=action,
        preset=preset,
        direction=direction,
        request_id=request_id,
    )


class CameraStillPayload(BaseModel):
    camera_id: str
    trigger: StillTrigger
    timestamp: str = Field(default_factory=utc_now_iso)
    preset: str | None = None
    request_id: str | None = None
    content_type: str = "image/jpeg"
    image_b64: str

    @classmethod
    def from_jpeg(
        cls,
        *,
        camera_id: str,
        trigger: StillTrigger,
        jpeg_bytes: bytes,
        preset: str | None = None,
        request_id: str | None = None,
        timestamp: str | None = None,
    ) -> CameraStillPayload:
        return cls(
            camera_id=camera_id,
            trigger=trigger,
            timestamp=timestamp or utc_now_iso(),
            preset=preset,
            request_id=request_id,
            image_b64=base64.b64encode(jpeg_bytes).decode("ascii"),
        )

    def to_json(self) -> str:
        return self.model_dump_json()

    def log_summary(self) -> dict[str, object]:
        """Safe structured-log summary that never exposes image_b64."""
        approx_bytes = (len(self.image_b64) * 3) // 4 - self.image_b64.count("=")
        return {
            "camera_id": self.camera_id,
            "trigger": self.trigger,
            "timestamp": self.timestamp,
            "preset": self.preset,
            "request_id": self.request_id,
            "content_type": self.content_type,
            "size_bytes": approx_bytes,
        }


class CameraStatePayload(BaseModel):
    camera_id: str
    online: bool
    privacy_mode: bool
    kill_switch: bool
    busy: bool
    available_presets: list[str] = Field(default_factory=list)
    current_preset: str | None = None
    updated_at: str = Field(default_factory=utc_now_iso)

    def to_json(self) -> str:
        return self.model_dump_json()


class CameraErrorPayload(BaseModel):
    camera_id: str
    request_id: str | None = None
    code: ErrorCode
    message: str
    timestamp: str = Field(default_factory=utc_now_iso)

    def to_json(self) -> str:
        return self.model_dump_json()
