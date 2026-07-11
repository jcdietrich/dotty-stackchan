from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from config import XIAOZHI_HOST, XIAOZHI_HTTP_PORT
from dispatch.xiaozhi import XiaozhiAdminClient
from perception.state import PerceptionState

log = logging.getLogger("dotty-behaviour.routes.jane")

router = APIRouter(prefix="/api/jane", tags=["jane"])


class ControlRequest(BaseModel):
    action: str
    text: str | None = None
    yaw_deg: int = 0
    pitch_deg: int = 0
    fresh: bool = True
    asset: str | None = None


class ThinkingRequest(BaseModel):
    active: bool



class TouchRequest(BaseModel):
    text: str

def get_perception_state(request: Request) -> PerceptionState:
    state = getattr(request.app.state, "perception", None)
    if state is None:
        raise RuntimeError("PerceptionState not attached to app.state")
    return state


def get_kid_mode(request: Request) -> bool:
    return bool(getattr(request.app.state, "kid_mode", False))


async def _build_device_id(xiaozhi: XiaozhiAdminClient) -> str | None:
    """Resolve the target device-id: the device currently connected to xiaozhi.

    Returns None if none is connected (callers surface a friendly error).
    Previously derived the id from the xiaozhi host IP (e.g. "192.168.86.199"
    -> "192"), which never matched the device MAC, so every say/aim/photo 503'd.
    """
    devices = await xiaozhi.list_devices()
    return devices[0] if devices else None


def _summarise_state(state: PerceptionState) -> str:
    parts: list[str] = []
    if state.vision_cache:
        latest = max(state.vision_cache.values(), key=lambda v: v.get("ts_wall", 0))
        parts.append(f"Vision: {latest.get('text', 'nothing visible')}")
    if state.audio_cache:
        latest = max(state.audio_cache.values(), key=lambda v: v.get("ts_wall", 0))
        parts.append(f"Audio: {latest.get('text', 'silence')}")
    face_cache = getattr(state, "face_cache", {})
    if face_cache:
        parts.append(f"Face: {', '.join(face_cache.keys())}")
    if state.scene_synthesis_cache:
        latest = max(state.scene_synthesis_cache.values(), key=lambda v: v.get("ts_wall", 0))
        parts.append(f"Scene: {latest.get('text', '')}")
    touch = getattr(state, "touch_percept", None)
    if touch:
        parts.append(f"Touch: {touch}")
    return "; ".join(parts) if parts else "No perception data available."


@router.post("/control")
async def jane_control(
    body: ControlRequest,
    xiaozhi: XiaozhiAdminClient = Depends(lambda: XiaozhiAdminClient(XIAOZHI_HOST, XIAOZHI_HTTP_PORT)),
    state: PerceptionState = Depends(get_perception_state),
    kid_mode: bool = Depends(get_kid_mode),
) -> dict[str, Any]:
    device_id = await _build_device_id(xiaozhi)
    if not device_id:
        return {"ok": False, "data": "Dotty is not configured."}

    if kid_mode and body.action in ("say", "aim"):
        return {"ok": False, "data": f"Kid mode is active — Dotty can't {body.action} right now."}

    if body.action == "say":
        if not body.text:
            return {"ok": False, "data": "No text provided for say action."}
        ok = await xiaozhi.say(device_id, body.text)
        return {"ok": ok, "data": body.text if ok else "Dotty couldn't speak."}

    elif body.action == "take_photo":
        if body.fresh:
            state.vision_cache.pop(device_id, None)
            event = state.register_vision_waiter(device_id)
            await xiaozhi.take_photo(device_id, "Look around")
            try:
                await asyncio.wait_for(event.wait(), timeout=15.0)
                latest = state.vision_cache.get(device_id)
                if latest:
                    return {"ok": True, "data": latest.get("description", "Nothing visible."), "device_id": device_id}
            except asyncio.TimeoutError:
                pass
            finally:
                state.unregister_vision_waiter(device_id, event)
        else:
            vision = state.vision_cache
            if vision:
                latest = max(vision.values(), key=lambda v: v.get("ts_wall", 0))
                return {"ok": True, "data": latest.get("description", "Nothing visible."), "device_id": device_id}
        return {"ok": True, "data": "Dotty's camera is not available right now."}

    elif body.action == "abort":
        ok = await xiaozhi.abort(device_id)
        return {"ok": ok, "data": "Aborted" if ok else "Couldn't abort."}

    elif body.action == "aim":
        ok = await xiaozhi.set_head_angles(device_id, body.yaw_deg, body.pitch_deg, speed=30)
        return {"ok": ok, "data": f"Aimed at yaw={body.yaw_deg}, pitch={body.pitch_deg}" if ok else "Couldn't aim."}

    elif body.action == "get_state":
        return {"ok": True, "data": _summarise_state(state)}

    elif body.action == "dance":
        ok = await xiaozhi.set_state(device_id, "dance")
        return {"ok": ok, "data": "Dotty started dancing." if ok else "Couldn't dance."}

    elif body.action == "play_asset":
        if not body.asset:
            return {"ok": False, "data": "No asset path provided."}
        ok = await xiaozhi.play_asset(device_id, body.asset)
        return {"ok": ok, "data": f"Playing asset {body.asset}." if ok else "Couldn't play asset."}

    else:
        return {"ok": False, "data": f"Unknown action: {body.action}"}


@router.post("/thinking")
async def jane_thinking(
    body: ThinkingRequest,
    xiaozhi: XiaozhiAdminClient = Depends(lambda: XiaozhiAdminClient(XIAOZHI_HOST, XIAOZHI_HTTP_PORT)),
) -> dict[str, Any]:
    device_id = await _build_device_id(xiaozhi)
    if not device_id:
        return {"ok": False, "data": "Dotty is not configured."}
    state_name = "story_time" if body.active else "idle"
    ok = await xiaozhi.set_state(device_id, state_name)
    return {"ok": ok, "data": f"Thinking={'on' if body.active else 'off'}" if ok else "Couldn't set state."}


@router.get("/state")
async def jane_state(
    fresh: bool = False,
    xiaozhi: XiaozhiAdminClient = Depends(lambda: XiaozhiAdminClient(XIAOZHI_HOST, XIAOZHI_HTTP_PORT)),
    state: PerceptionState = Depends(get_perception_state),
) -> dict[str, Any]:
    device_id = await _build_device_id(xiaozhi)
    if fresh and device_id:
        await xiaozhi.take_photo(device_id, "Look around")
    return {"ok": True, "data": _summarise_state(state)}


@router.get("/touch")
async def jane_touch(
    state: PerceptionState = Depends(get_perception_state),
) -> dict[str, Any]:
    touch = getattr(state, "touch_percept", None)
    if not touch:
        return {"ok": True, "data": None}
    return {"ok": True, "data": touch}


@router.post("/touch")
async def jane_touch_store(
    body: TouchRequest,
    state: PerceptionState = Depends(get_perception_state),
) -> dict[str, Any]:
    state.touch_percept = body.text
    return {"ok": True, "data": body.text}
