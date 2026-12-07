"""Home Assistant WebSocket state tracker with fail-closed guardrails."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import websockets

from .config import BridgeConfig, CameraConfig
from .ha_client import HAClient
from .models import CameraStatePayload

logger = logging.getLogger(__name__)

UNAVAILABLE_STATES = {"unknown", "unavailable", "", None}

StateChangeCallback = Callable[[str], Awaitable[None]]
MotionEventCallback = Callable[[str, str], Awaitable[None]]


@dataclass
class TrackedCameraState:
    camera_id: str
    online: bool = False
    privacy_raw: str | None = None
    current_preset: str | None = None
    cached_presets: list[str] = field(default_factory=list)
    busy: bool = False


class HAStateTracker:
    """Tracks Home Assistant entity state with fail-closed guardrail semantics."""

    def __init__(
        self,
        config: BridgeConfig,
        *,
        on_state_change: StateChangeCallback | None = None,
        on_motion_event: MotionEventCallback | None = None,
    ) -> None:
        self._config = config
        self._on_state_change = on_state_change
        self._on_motion_event = on_motion_event
        self._connected = False
        self._kill_switch_raw: str | None = None
        self._cameras: dict[str, TrackedCameraState] = {
            cam.camera_id: TrackedCameraState(
                camera_id=cam.camera_id,
                cached_presets=list(cam.allowed_presets or []),
            )
            for cam in config.cameras
        }
        self._entity_map = self._build_entity_map(config)

    @staticmethod
    def _build_entity_map(config: BridgeConfig) -> dict[str, tuple[str, str]]:
        mapping: dict[str, tuple[str, str]] = {}
        for cam in config.cameras:
            mapping[cam.camera_entity] = (cam.camera_id, "camera")
            mapping[cam.privacy_switch_entity] = (cam.camera_id, "privacy")
            mapping[cam.preset_select_entity] = (cam.camera_id, "preset")
            if cam.motion_sensor_entity:
                mapping[cam.motion_sensor_entity] = (cam.camera_id, "motion")
            if cam.person_sensor_entity:
                mapping[cam.person_sensor_entity] = (cam.camera_id, "person")
        return mapping

    def _is_kill_switch_active(self) -> bool:
        if not self._connected:
            return True
        return self._kill_switch_raw != "off"

    def _is_privacy_active(self, cam_state: TrackedCameraState) -> bool:
        if not self._connected:
            return True
        return cam_state.privacy_raw != "off"

    def is_connected(self) -> bool:
        return self._connected

    def snapshot(self, camera_id: str) -> CameraStatePayload:
        cam_state = self._cameras[camera_id]
        cam_cfg: CameraConfig = self._config.camera_by_id(camera_id)  # type: ignore[assignment]
        presets = (
            list(cam_cfg.allowed_presets)
            if cam_cfg.allowed_presets is not None
            else list(cam_state.cached_presets)
        )
        return CameraStatePayload(
            camera_id=camera_id,
            online=self._connected and cam_state.online,
            privacy_mode=self._is_privacy_active(cam_state),
            kill_switch=self._is_kill_switch_active(),
            busy=cam_state.busy,
            available_presets=presets,
            current_preset=cam_state.current_preset,
        )

    async def set_busy(self, camera_id: str, busy: bool) -> None:
        cam_state = self._cameras[camera_id]
        if cam_state.busy != busy:
            cam_state.busy = busy
            await self._emit_state_change(camera_id)

    async def _emit_state_change(self, camera_id: str) -> None:
        if self._on_state_change:
            await self._on_state_change(camera_id)

    async def _emit_all_state_changes(self) -> None:
        for camera_id in self._cameras:
            await self._emit_state_change(camera_id)

    def _apply_entity_state(self, entity_id: str, state_obj: dict[str, Any]) -> str | None:
        state_val = state_obj.get("state")
        attrs = state_obj.get("attributes") or {}

        if entity_id == self._config.kill_switch_entity:
            self._kill_switch_raw = str(state_val) if state_val is not None else None
            return "__all__"

        target = self._entity_map.get(entity_id)
        if not target:
            return None

        camera_id, role = target
        cam_state = self._cameras[camera_id]
        if role == "camera":
            cam_state.online = state_val not in UNAVAILABLE_STATES
            return camera_id
        if role == "privacy":
            cam_state.privacy_raw = str(state_val) if state_val is not None else None
            return camera_id
        if role == "preset":
            if state_val not in UNAVAILABLE_STATES:
                cam_state.current_preset = str(state_val)
                options = attrs.get("options")
                if isinstance(options, list) and options:
                    cam_state.cached_presets = [str(opt) for opt in options]
            else:
                cam_state.current_preset = None
            return camera_id
        return None

    async def apply_initial_states(self, states: list[dict[str, Any]]) -> None:
        self._connected = True
        for item in states:
            entity_id = item.get("entity_id")
            if isinstance(entity_id, str):
                self._apply_entity_state(entity_id, item)
        await self._emit_all_state_changes()

    async def handle_state_changed(
        self,
        entity_id: str,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> None:
        if new_state is None:
            return

        changed_target = self._apply_entity_state(entity_id, new_state)
        if changed_target == "__all__":
            await self._emit_all_state_changes()
        elif changed_target:
            await self._emit_state_change(changed_target)

        target = self._entity_map.get(entity_id)
        if not target:
            return
        camera_id, role = target
        if role in ("motion", "person"):
            old_val = (old_state or {}).get("state")
            new_val = new_state.get("state")
            if old_val == "off" and new_val == "on" and self._on_motion_event:
                await self._on_motion_event(camera_id, role)

    async def handle_disconnect(self) -> None:
        """Fail closed immediately on WebSocket loss while preserving cached presets."""
        self._connected = False
        self._kill_switch_raw = None
        for cam_state in self._cameras.values():
            cam_state.online = False
            cam_state.privacy_raw = None
        await self._emit_all_state_changes()

    async def run_forever(self, ha_client: HAClient, stop_event: asyncio.Event) -> None:
        """Connect to Home Assistant WebSocket and stream state_changed events with backoff."""
        ws_url = self._config.home_assistant.ws_url
        assert ws_url is not None
        token = self._config.home_assistant.token.get_secret_value()
        backoff = 1.0

        while not stop_event.is_set():
            try:
                async with websockets.connect(ws_url, ping_interval=30, ping_timeout=15) as ws:
                    auth_req = json.loads(await ws.recv())
                    if auth_req.get("type") != "auth_required":
                        raise RuntimeError(f"Unexpected HA WS greeting: {auth_req.get('type')}")

                    await ws.send(json.dumps({"type": "auth", "access_token": token}))
                    auth_resp = json.loads(await ws.recv())
                    if auth_resp.get("type") != "auth_ok":
                        raise RuntimeError("HA WebSocket authentication failed")

                    await ws.send(
                        json.dumps(
                            {"id": 1, "type": "subscribe_events", "event_type": "state_changed"}
                        )
                    )
                    sub_resp = json.loads(await ws.recv())
                    if not sub_resp.get("success", False):
                        raise RuntimeError("HA WebSocket state_changed subscription failed")

                    initial_states = await ha_client.get_states()
                    await self.apply_initial_states(initial_states)
                    backoff = 1.0
                    logger.info("Connected to Home Assistant WebSocket and synced states")

                    while not stop_event.is_set():
                        try:
                            raw_msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        msg = json.loads(raw_msg)
                        if msg.get("type") == "event":
                            data = (msg.get("event") or {}).get("data") or {}
                            entity_id = data.get("entity_id")
                            if isinstance(entity_id, str):
                                await self.handle_state_changed(
                                    entity_id,
                                    data.get("old_state"),
                                    data.get("new_state"),
                                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("HA WebSocket disconnected (%s); failing closed", type(exc).__name__)
                await self.handle_disconnect()
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 30.0)
