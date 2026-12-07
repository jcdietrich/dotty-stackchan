"""Authenticated/TLS MQTT transport for camera commands, stills, state, and errors."""

from __future__ import annotations

import asyncio
import logging
import ssl
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from .config import MqttConfig
from .models import CameraErrorPayload, CameraStatePayload, CameraStillPayload

logger = logging.getLogger(__name__)

CommandCallback = Callable[[str, bytes], Awaitable[None]]
ConnectedCallback = Callable[[], Awaitable[None]]


class MqttPublisher(Protocol):
    async def publish(
        self, topic: str, payload: str, *, retain: bool = False, qos: int = 1
    ) -> Any: ...


def build_tls_context(config: MqttConfig) -> ssl.SSLContext | None:
    """Build strict TLS context when tls_enabled is True, or None for local plaintext."""
    if not config.tls_enabled:
        return None
    ctx = ssl.create_default_context(cafile=config.ca_cert)
    if config.tls_verify:
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


class MqttTransport:
    """Publishes non-retained stills/errors, retained per-camera state, and routes inbound commands."""

    def __init__(
        self,
        config: MqttConfig,
        *,
        on_command: CommandCallback | None,
        on_connected: ConnectedCallback | None = None,
    ) -> None:
        self._config = config
        self._on_command = on_command
        self._on_connected = on_connected
        self._client: MqttPublisher | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._prefix = config.topic_prefix

    def attach_client(self, client: MqttPublisher | None) -> None:
        self._client = client

    def cmd_subscription_topic(self) -> str:
        return f"{self._prefix}/+/cmd"

    def _parse_cmd_camera_id(self, topic: str) -> str | None:
        expected_prefix = f"{self._prefix}/"
        if not topic.startswith(expected_prefix) or not topic.endswith("/cmd"):
            return None
        middle = topic[len(expected_prefix) : -len("/cmd")]
        if not middle or "/" in middle:
            return None
        return middle

    async def publish_still(self, still: CameraStillPayload) -> None:
        if self._client is None:
            logger.warning("Dropping still publish while MQTT disconnected: %s", still.log_summary())
            return
        topic = f"{self._prefix}/{still.camera_id}/still"
        # R14: stills MUST NEVER be retained and image_b64 MUST NEVER be logged
        try:
            await self._client.publish(topic, still.to_json(), retain=False, qos=1)
        except Exception as exc:
            logger.warning(
                "MQTT still publish failed (%s): %s", type(exc).__name__, still.log_summary()
            )
            return
        logger.info("Published still %s", still.log_summary())

    async def publish_error(self, error: CameraErrorPayload) -> None:
        if self._client is None:
            logger.warning("Dropping error publish while MQTT disconnected: %s", error.code)
            return
        topic = f"{self._prefix}/{error.camera_id}/error"
        try:
            await self._client.publish(topic, error.to_json(), retain=False, qos=1)
        except Exception as exc:
            logger.warning(
                "MQTT error publish failed (%s) camera_id=%s code=%s",
                type(exc).__name__,
                error.camera_id,
                error.code,
            )
            return
        logger.info(
            "Published command error camera_id=%s code=%s request_id=%s",
            error.camera_id,
            error.code,
            error.request_id,
        )

    async def publish_state(self, state: CameraStatePayload) -> None:
        if self._client is None:
            return
        topic = f"{self._prefix}/{state.camera_id}/state"
        # R11: per-camera state is always retained
        try:
            await self._client.publish(topic, state.to_json(), retain=True, qos=1)
        except Exception as exc:
            logger.warning(
                "MQTT state publish failed (%s) camera_id=%s",
                type(exc).__name__,
                state.camera_id,
            )

    async def handle_inbound_message(
        self, topic: str, payload: bytes | str, *, retain: bool
    ) -> None:
        if retain:
            logger.warning("Dropping retained inbound MQTT command on topic=%s", topic)
            return

        camera_id = self._parse_cmd_camera_id(topic)
        if camera_id is None or self._on_command is None:
            return

        raw_bytes = payload.encode("utf-8") if isinstance(payload, str) else payload
        task = asyncio.create_task(self._run_command_safe(camera_id, raw_bytes))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_command_safe(self, camera_id: str, payload: bytes) -> None:
        assert self._on_command is not None
        try:
            await self._on_command(camera_id, payload)
        except Exception:
            logger.exception("Unhandled error processing command for camera_id=%s", camera_id)

    async def drain_tasks(self) -> None:
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def run_forever(self, stop_event: asyncio.Event) -> None:
        """Connect to MQTT broker via aiomqtt with reconnect backoff."""
        import aiomqtt  # imported lazily so unit tests run without broker dependency

        tls_context = build_tls_context(self._config)
        backoff = 1.0

        while not stop_event.is_set():
            try:
                async with aiomqtt.Client(
                    hostname=self._config.host,
                    port=self._config.port,
                    username=self._config.username,
                    password=self._config.password.get_secret_value(),
                    tls_context=tls_context,
                ) as client:
                    self.attach_client(client)
                    await client.subscribe(self.cmd_subscription_topic(), qos=1)
                    backoff = 1.0
                    logger.info(
                        "Connected to MQTT broker %s:%d (prefix=%s)",
                        self._config.host,
                        self._config.port,
                        self._prefix,
                    )
                    if self._on_connected:
                        await self._on_connected()

                    async for message in client.messages:
                        if stop_event.is_set():
                            break
                        raw = message.payload
                        if isinstance(raw, (bytes, bytearray)):
                            payload_bytes = bytes(raw)
                        elif isinstance(raw, str):
                            payload_bytes = raw.encode("utf-8")
                        else:
                            payload_bytes = b""
                        await self.handle_inbound_message(
                            str(message.topic),
                            payload_bytes,
                            retain=bool(getattr(message, "retain", False)),
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "MQTT disconnected (%s: %s) target=%s:%d user=%s tls=%s; reconnecting in %.1fs",
                    type(exc).__name__,
                    str(exc) or "no details",
                    self._config.host,
                    self._config.port,
                    self._config.username,
                    self._config.tls_enabled,
                    backoff,
                )
            finally:
                self.attach_client(None)

            if not stop_event.is_set():
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 30.0)
