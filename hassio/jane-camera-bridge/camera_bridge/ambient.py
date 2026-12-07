"""Phase 2 ambient motion/person still consumer with cooldown and post-move echo suppression."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Literal

from .config import BridgeConfig
from .engine import CameraEngine
from .ha_client import HAClient, HAClientError
from .models import CameraStillPayload
from .state_tracker import HAStateTracker

logger = logging.getLogger(__name__)

StillPublisher = Callable[[CameraStillPayload], Awaitable[None]]
ClockFn = Callable[[], float]
MotionTriggerKind = Literal["motion", "person"]


class MotionStillConsumer:
    """Publishes throttled non-retained motion/person stills while honoring guardrails & echo windows."""

    def __init__(
        self,
        config: BridgeConfig,
        tracker: HAStateTracker,
        engine: CameraEngine,
        ha_client: HAClient,
        *,
        publish_still: StillPublisher,
        clock: ClockFn = time.monotonic,
    ) -> None:
        self._config = config
        self._tracker = tracker
        self._engine = engine
        self._ha = ha_client
        self._publish_still = publish_still
        self._clock = clock
        self._last_published: dict[str, float] = {}

    def _is_blocked(self, camera_id: str) -> bool:
        snap = self._tracker.snapshot(camera_id)
        if snap.kill_switch or snap.privacy_mode or not snap.online:
            return True
        if self._engine.is_echo_suppressed(camera_id):
            return True
        return False

    async def handle_motion_event(self, camera_id: str, trigger_kind: str) -> None:
        if not self._config.ambient_enabled:
            return
        if trigger_kind not in ("motion", "person"):
            return
        cam_cfg = self._config.camera_by_id(camera_id)
        if cam_cfg is None:
            return

        if self._is_blocked(camera_id):
            logger.debug("Suppressing ambient %s still on %s (guardrail/echo)", trigger_kind, camera_id)
            return

        now = self._clock()
        cooldown = self._config.timing.motion_cooldown_seconds
        last = self._last_published.get(camera_id)
        if cooldown > 0.0 and last is not None and (now - last) < cooldown:
            logger.debug("Suppressing ambient %s still on %s (cooldown)", trigger_kind, camera_id)
            return

        lock = self._engine.camera_lock(camera_id)
        if lock.locked():
            # Do not queue stale motion captures behind an active PTZ command
            logger.debug("Suppressing ambient %s still on %s (camera busy)", trigger_kind, camera_id)
            return

        async with lock:
            if self._is_blocked(camera_id):
                return
            now_inner = self._clock()
            last_inner = self._last_published.get(camera_id)
            if cooldown > 0.0 and last_inner is not None and (now_inner - last_inner) < cooldown:
                return

            try:
                jpeg = await self._ha.fetch_snapshot(cam_cfg.camera_entity)
            except HAClientError as exc:
                logger.warning("Ambient snapshot failed for %s: %s", camera_id, exc)
                return

            self._last_published[camera_id] = self._clock()
            snap = self._tracker.snapshot(camera_id)
            still = CameraStillPayload.from_jpeg(
                camera_id=camera_id,
                trigger=trigger_kind,  # type: ignore[arg-type]
                jpeg_bytes=jpeg,
                preset=snap.current_preset,
                request_id=None,
            )
            await self._publish_still(still)
