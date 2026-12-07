"""Per-camera command engine enforcing guardrails, rate limits, serialization, and settle-capture."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from .config import BridgeConfig, CameraConfig
from .ha_client import HAClient, HAClientError
from .models import (
    CameraErrorPayload,
    CameraStillPayload,
    CommandParseError,
    ErrorCode,
    parse_command_payload,
)
from .state_tracker import HAStateTracker

logger = logging.getLogger(__name__)

StillPublisher = Callable[[CameraStillPayload], Awaitable[None]]
ErrorPublisher = Callable[[CameraErrorPayload], Awaitable[None]]
ClockFn = Callable[[], float]
SleepFn = Callable[[float], Awaitable[None]]


class CameraEngine:
    """Executes validated camera commands with per-camera locks and fail-closed guardrails."""

    def __init__(
        self,
        config: BridgeConfig,
        tracker: HAStateTracker,
        ha_client: HAClient,
        *,
        publish_still: StillPublisher,
        publish_error: ErrorPublisher,
        clock: ClockFn = time.monotonic,
        sleep: SleepFn = asyncio.sleep,
    ) -> None:
        self._config = config
        self._tracker = tracker
        self._ha = ha_client
        self._publish_still = publish_still
        self._publish_error = publish_error
        self._clock = clock
        self._sleep = sleep

        self._locks: dict[str, asyncio.Lock] = {
            cam.camera_id: asyncio.Lock() for cam in config.cameras
        }
        self._last_accepted: dict[str, float] = {}
        self._echo_suppress_until: dict[str, float] = {}

    def camera_lock(self, camera_id: str) -> asyncio.Lock:
        return self._locks[camera_id]

    def is_echo_suppressed(self, camera_id: str) -> bool:
        deadline = self._echo_suppress_until.get(camera_id, 0.0)
        return self._clock() < deadline

    def _guardrail_error(self, camera_id: str) -> tuple[ErrorCode, str] | None:
        snap = self._tracker.snapshot(camera_id)
        if snap.kill_switch:
            return ("kill_switch", "Manual kill switch is active or unavailable")
        if snap.privacy_mode:
            return ("privacy_mode", f"Privacy mode is active or unavailable on {camera_id}")
        if not snap.online:
            return ("camera_offline", f"Camera {camera_id} is offline")
        return None

    async def _emit_error(
        self,
        camera_id: str,
        code: ErrorCode,
        message: str,
        request_id: str | None = None,
    ) -> None:
        err = CameraErrorPayload(
            camera_id=camera_id,
            request_id=request_id,
            code=code,
            message=message,
        )
        await self._publish_error(err)

    async def handle_raw_command(self, camera_id: str, raw_payload: bytes | str) -> None:
        cam_cfg: CameraConfig | None = self._config.camera_by_id(camera_id)
        if cam_cfg is None:
            # Drop unallowlisted camera IDs silently without reflecting onto untrusted error topics
            logger.warning("Dropping command for unallowlisted camera_id=%r", camera_id)
            return

        try:
            cmd = parse_command_payload(raw_payload)
        except CommandParseError as exc:
            await self._emit_error(camera_id, "invalid_command", str(exc))
            return

        # Check fail-closed guardrails BEFORE dynamic preset cache (handles cold-boot privacy mode)
        blocked = self._guardrail_error(camera_id)
        if blocked is not None:
            code, msg = blocked
            await self._emit_error(camera_id, code, msg, request_id=cmd.request_id)
            return

        if cmd.action == "preset":
            snap = self._tracker.snapshot(camera_id)
            if cmd.preset not in snap.available_presets:
                await self._emit_error(
                    camera_id,
                    "invalid_command",
                    f"Unknown preset {cmd.preset!r} for camera {camera_id}",
                    request_id=cmd.request_id,
                )
                return

        # Per-camera rate limit
        min_interval = self._config.timing.command_min_interval_seconds
        now = self._clock()
        last = self._last_accepted.get(camera_id)
        if min_interval > 0.0 and last is not None and (now - last) < min_interval:
            await self._emit_error(
                camera_id,
                "rate_limited",
                f"Rate limit active for {camera_id}; wait before sending another command",
                request_id=cmd.request_id,
            )
            return
        self._last_accepted[camera_id] = now

        lock = self._locks[camera_id]
        async with lock:
            # Re-check guardrails inside lock to close toggle-race windows
            blocked = self._guardrail_error(camera_id)
            if blocked is not None:
                code, msg = blocked
                await self._emit_error(camera_id, code, msg, request_id=cmd.request_id)
                return

            await self._tracker.set_busy(camera_id, True)
            try:
                if cmd.action in ("preset", "nudge"):
                    settle = self._config.timing.settle_seconds
                    echo_secs = self._config.timing.echo_suppression_seconds
                    # Open echo window BEFORE moving the motor so motion events during move are suppressed
                    self._echo_suppress_until[camera_id] = self._clock() + settle + echo_secs

                    if cmd.action == "preset":
                        assert cmd.preset is not None
                        await self._ha.move_to_preset(cam_cfg.preset_select_entity, cmd.preset)
                    else:
                        assert cmd.direction is not None
                        await self._ha.nudge(cam_cfg, cmd.direction)

                    if settle > 0.0:
                        await self._sleep(settle)

                    # Re-check guardrails after settle in case privacy/kill switch flipped mid-move
                    blocked_after = self._guardrail_error(camera_id)
                    if blocked_after is not None:
                        code, msg = blocked_after
                        await self._emit_error(camera_id, code, msg, request_id=cmd.request_id)
                        return

                    jpeg = await self._ha.fetch_snapshot(cam_cfg.camera_entity)
                    self._echo_suppress_until[camera_id] = self._clock() + echo_secs
                    preset_label = (
                        cmd.preset
                        if cmd.action == "preset"
                        else self._tracker.snapshot(camera_id).current_preset
                    )
                    still = CameraStillPayload.from_jpeg(
                        camera_id=camera_id,
                        trigger="post-move",
                        jpeg_bytes=jpeg,
                        preset=preset_label,
                        request_id=cmd.request_id,
                    )
                    await self._publish_still(still)
                else:
                    jpeg = await self._ha.fetch_snapshot(cam_cfg.camera_entity)
                    still = CameraStillPayload.from_jpeg(
                        camera_id=camera_id,
                        trigger="on-demand",
                        jpeg_bytes=jpeg,
                        preset=self._tracker.snapshot(camera_id).current_preset,
                        request_id=cmd.request_id,
                    )
                    await self._publish_still(still)
            except HAClientError as exc:
                await self._emit_error(
                    camera_id,
                    "ha_error",
                    str(exc),
                    request_id=cmd.request_id,
                )
            finally:
                await self._tracker.set_busy(camera_id, False)
