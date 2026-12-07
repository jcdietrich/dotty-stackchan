"""Async Home Assistant REST API client for camera PTZ, presets, and snapshots."""

from __future__ import annotations

from typing import Any

import httpx

from .config import CameraConfig, HomeAssistantConfig

MAX_SNAPSHOT_BYTES = 10 * 1024 * 1024  # 10 MiB safety cap
JPEG_SOI = b"\xff\xd8"


class HAClientError(RuntimeError):
    """Raised on Home Assistant REST API failures without exposing credentials."""


class HAClient:
    def __init__(
        self,
        config: HomeAssistantConfig,
        *,
        timeout: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._config = config
        self._timeout = timeout
        self._external_client = http_client is not None
        self._http = http_client or httpx.AsyncClient(
            base_url=config.url,
            timeout=timeout,
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._config.token.get_secret_value()}",
        }

    async def aclose(self) -> None:
        if not self._external_client:
            await self._http.aclose()

    async def _post_service(self, domain: str, service: str, payload: dict[str, Any]) -> None:
        path = f"/services/{domain}/{service}"
        try:
            resp = await self._http.post(
                path,
                json=payload,
                headers=self._headers(),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise HAClientError(f"HA service {domain}.{service} request failed: {type(exc).__name__}") from exc

        if resp.status_code < 200 or resp.status_code >= 300:
            raise HAClientError(
                f"HA service {domain}.{service} returned HTTP {resp.status_code}"
            )

    async def move_to_preset(self, select_entity: str, preset: str) -> None:
        await self._post_service(
            "select",
            "select_option",
            {"entity_id": select_entity, "option": preset},
        )

    async def nudge(self, camera_cfg: CameraConfig, direction: str) -> None:
        button_entity = camera_cfg.ptz_button_for(direction)
        if button_entity:
            await self._post_service("button", "press", {"entity_id": button_entity})
            return

        axis_key = "pan" if direction in ("left", "right") else "tilt"
        await self._post_service(
            "tapo_control",
            "ptz",
            {"entity_id": camera_cfg.camera_entity, axis_key: direction.upper()},
        )

    async def fetch_snapshot(self, camera_entity: str) -> bytes:
        path = f"/camera_proxy/{camera_entity}"
        try:
            resp = await self._http.get(
                path,
                headers=self._headers(),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise HAClientError(f"HA snapshot {camera_entity} failed: {type(exc).__name__}") from exc

        if resp.status_code < 200 or resp.status_code >= 300:
            raise HAClientError(
                f"HA snapshot {camera_entity} returned HTTP {resp.status_code}"
            )

        data = resp.content
        if not data or len(data) > MAX_SNAPSHOT_BYTES or not data.startswith(JPEG_SOI):
            raise HAClientError(
                f"HA snapshot {camera_entity} returned invalid JPEG payload ({len(data)} bytes)"
            )
        return data

    async def get_states(self) -> list[dict[str, Any]]:
        try:
            resp = await self._http.get(
                "/states",
                headers=self._headers(),
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise HAClientError(f"HA get_states failed: {type(exc).__name__}") from exc

        if resp.status_code < 200 or resp.status_code >= 300:
            raise HAClientError(f"HA get_states returned HTTP {resp.status_code}")

        body = resp.json()
        if not isinstance(body, list):
            raise HAClientError("HA get_states returned unexpected non-list payload")
        return body
