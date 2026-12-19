"""Home Assistant MQTT Discovery bridge for Dotty StackChan.

Exposes Dotty as a native Home Assistant device (`Dotty StackChan`) over
HAOS's `core_mosquitto` broker using MQTT Discovery (`homeassistant/.../config`):

Controls:
  - select.dotty_state         (idle / talk / story_time / security / sleep / dance)
  - switch.dotty_kid_mode      (writes kid-mode state file + dispatches device toggle)
  - switch.dotty_smart_mode    (writes smart-mode state file + dispatches device toggle)
  - text.dotty_say             (speaks text aloud via /xiaozhi/admin/say)
  - select.dotty_avatar_skin   (rocky / bean / blocky / visor / default via MCP)
  - number.dotty_volume        (0..100 via MCP self.audio_speaker.set_volume)
  - button.dotty_take_photo    (triggers /xiaozhi/admin/take-photo)
  - button.dotty_abort         (triggers /xiaozhi/admin/abort)

Telemetry:
  - binary_sensor.dotty_connected     (connectivity: StackChan WS connected)
  - binary_sensor.dotty_listening     (chat_status.listening)
  - binary_sensor.dotty_face_detected (occupancy: face_detected / face_lost)
  - binary_sensor.dotty_head_petted   (head_pet_started / head_pet_ended)
  - sensor.dotty_last_event           (latest perception event + attributes)
  - sensor.dotty_last_response        (timestamp + text/request_text/source/latency_ms attributes)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Callable

try:
    import paho.mqtt.client as paho_mqtt
except ImportError:  # pragma: no cover - optional in bare local venvs
    paho_mqtt = None  # type: ignore[assignment]

from dispatch import XiaozhiAdminClient
from perception import PerceptionEvent, PerceptionState

log = logging.getLogger("dotty-behaviour.consumers.ha_mqtt")

VALID_STATES = ("idle", "talk", "story_time", "security", "sleep", "dance")
VALID_AVATAR_SKINS = ("rocky", "bean", "blocky", "visor", "default")


def _utc_iso(ts: float | None = None) -> str:
    dt = (
        datetime.fromtimestamp(ts, tz=timezone.utc)
        if ts is not None
        else datetime.now(tz=timezone.utc)
    )
    return dt.isoformat(timespec="seconds")


def _read_bool_file(path: Path, default: bool = False) -> bool:
    try:
        raw = path.read_text(encoding="utf-8").strip().lower()
    except OSError:
        return default
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def _write_bool_file(path: Path, enabled: bool) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("true\n" if enabled else "false\n", encoding="utf-8")
    except OSError as exc:
        log.warning("failed writing toggle state %s: %s", path, exc)


def build_discovery_payloads(
    *,
    topic_prefix: str = "dotty",
    discovery_prefix: str = "homeassistant",
    device_id: str = "dotty_stackchan",
    device_name: str = "Dotty StackChan",
    sw_version: str = "0.3.0",
) -> list[tuple[str, dict[str, Any]]]:
    """Build (discovery_topic, config_dict) pairs for all Dotty HA entities."""
    p = topic_prefix.strip("/")
    dp = discovery_prefix.strip("/")
    avail_topic = f"{p}/status"
    device = {
        "identifiers": [device_id],
        "name": device_name,
        "manufacturer": "M5Stack / Dotty",
        "model": "StackChan CoreS3",
        "sw_version": sw_version,
    }

    def _entry(
        component: str,
        object_id: str,
        name: str,
        extra: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        cfg: dict[str, Any] = {
            "name": name,
            "unique_id": f"{device_id}_{object_id}",
            "default_entity_id": f"{component}.dotty_{object_id}",
            "availability_topic": avail_topic,
            "payload_available": "online",
            "payload_not_available": "offline",
            "device": device,
            **extra,
        }
        return f"{dp}/{component}/{device_id}/{object_id}/config", cfg

    return [
        # --- Controls ---
        _entry(
            "select",
            "state",
            "State",
            {
                "icon": "mdi:robot-happy",
                "options": list(VALID_STATES),
                "state_topic": f"{p}/state/state",
                "command_topic": f"{p}/state/set",
            },
        ),
        _entry(
            "switch",
            "kid_mode",
            "Kid Mode",
            {
                "icon": "mdi:shield-account",
                "state_topic": f"{p}/kid_mode/state",
                "command_topic": f"{p}/kid_mode/set",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "switch",
            "smart_mode",
            "Smart Mode",
            {
                "icon": "mdi:brain",
                "state_topic": f"{p}/smart_mode/state",
                "command_topic": f"{p}/smart_mode/set",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "text",
            "say",
            "Say",
            {
                "icon": "mdi:message-text",
                "state_topic": f"{p}/say/state",
                "command_topic": f"{p}/say/set",
                "max": 255,
            },
        ),
        _entry(
            "select",
            "avatar_skin",
            "Avatar Skin",
            {
                "icon": "mdi:face-recognition",
                "options": list(VALID_AVATAR_SKINS),
                "state_topic": f"{p}/avatar_skin/state",
                "command_topic": f"{p}/avatar_skin/set",
            },
        ),
        _entry(
            "number",
            "volume",
            "Volume",
            {
                "icon": "mdi:volume-high",
                "min": 0,
                "max": 100,
                "step": 5,
                "unit_of_measurement": "%",
                "state_topic": f"{p}/volume/state",
                "command_topic": f"{p}/volume/set",
            },
        ),
        _entry(
            "button",
            "take_photo",
            "Take Photo",
            {
                "icon": "mdi:camera",
                "command_topic": f"{p}/take_photo/set",
                "payload_press": "PRESS",
            },
        ),
        _entry(
            "button",
            "abort",
            "Stop Speaking",
            {
                "icon": "mdi:stop-circle-outline",
                "command_topic": f"{p}/abort/set",
                "payload_press": "PRESS",
            },
        ),
        # --- Telemetry ---
        _entry(
            "binary_sensor",
            "connected",
            "Connected",
            {
                "device_class": "connectivity",
                "state_topic": f"{p}/connected/state",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "binary_sensor",
            "listening",
            "Listening",
            {
                "icon": "mdi:microphone",
                "state_topic": f"{p}/listening/state",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "binary_sensor",
            "face_detected",
            "Face Detected",
            {
                "device_class": "occupancy",
                "state_topic": f"{p}/face_detected/state",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "binary_sensor",
            "head_petted",
            "Head Petted",
            {
                "icon": "mdi:hand-heart",
                "state_topic": f"{p}/head_petted/state",
                "payload_on": "ON",
                "payload_off": "OFF",
            },
        ),
        _entry(
            "sensor",
            "last_event",
            "Last Event",
            {
                "icon": "mdi:radar",
                "state_topic": f"{p}/last_event/state",
                "json_attributes_topic": f"{p}/last_event/attributes",
            },
        ),
        _entry(
            "sensor",
            "last_response",
            "Last Response",
            {
                "device_class": "timestamp",
                "icon": "mdi:chat-processing-outline",
                "state_topic": f"{p}/last_response/state",
                "json_attributes_topic": f"{p}/last_response/attributes",
            },
        ),
    ]


class HaMqttBridge:
    """Async consumer bridging Dotty's PerceptionState + XiaozhiAdminClient to HA MQTT."""

    def __init__(
        self,
        state: PerceptionState,
        xiaozhi: XiaozhiAdminClient,
        *,
        host: str,
        port: int = 1883,
        username: str = "",
        password: str = "",
        topic_prefix: str = "dotty",
        discovery_prefix: str = "homeassistant",
        kid_mode_file: Path = Path("/data/dotty/state/kid-mode"),
        smart_mode_file: Path = Path("/data/dotty/state/smart-mode"),
        sw_version: str = "0.3.0",
        poll_interval_sec: float = 10.0,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._state = state
        self._xiaozhi = xiaozhi
        self._host = host.strip()
        self._port = int(port)
        self._username = username
        self._password = password
        self._prefix = topic_prefix.strip("/") or "dotty"
        self._discovery_prefix = discovery_prefix.strip("/") or "homeassistant"
        self._kid_mode_file = Path(kid_mode_file)
        self._smart_mode_file = Path(smart_mode_file)
        self._sw_version = sw_version
        self._poll_interval_sec = max(2.0, float(poll_interval_sec))
        self._client_factory = client_factory

        self._client: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._cmd_queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=100)
        self._known_device_id: str = ""
        self._connected_state: bool | None = None
        self._current_state: str = "idle"
        self._avatar_skin: str = "rocky"
        self._volume: int = 70
        self._last_response_ts: str | None = None
        self._last_response_attrs: dict[str, Any] = {}

    def _topic(self, suffix: str) -> str:
        return f"{self._prefix}/{suffix.lstrip('/')}"

    def _publish(self, topic: str, payload: str, *, retain: bool = True, qos: int = 1) -> None:
        if self._client is None:
            return
        try:
            self._client.publish(topic, payload, qos=qos, retain=retain)
        except Exception as exc:
            log.warning("MQTT publish to %s failed: %s", topic, exc)

    def publish_discovery(self) -> None:
        for topic, cfg in build_discovery_payloads(
            topic_prefix=self._prefix,
            discovery_prefix=self._discovery_prefix,
            sw_version=self._sw_version,
        ):
            self._publish(topic, json.dumps(cfg), retain=True, qos=1)

    def publish_initial_states(self) -> None:
        self._publish(self._topic("status"), "online", retain=True, qos=1)
        self._publish(self._topic("state/state"), self._current_state)
        self._publish(
            self._topic("kid_mode/state"),
            "ON" if _read_bool_file(self._kid_mode_file, default=False) else "OFF",
        )
        self._publish(
            self._topic("smart_mode/state"),
            "ON" if _read_bool_file(self._smart_mode_file, default=False) else "OFF",
        )
        self._publish(self._topic("avatar_skin/state"), self._avatar_skin)
        self._publish(self._topic("volume/state"), str(self._volume))
        self._publish(self._topic("say/state"), "")
        self._publish(
            self._topic("connected/state"),
            "ON" if self._connected_state else "OFF",
        )
        self._publish(self._topic("listening/state"), "OFF")
        self._publish(self._topic("face_detected/state"), "OFF")
        self._publish(self._topic("head_petted/state"), "OFF")
        if self._last_response_ts is not None:
            self._publish(self._topic("last_response/state"), self._last_response_ts)
            self._publish(
                self._topic("last_response/attributes"),
                json.dumps(self._last_response_attrs),
            )

    def _on_connect(self, client: Any, _userdata: Any, _flags: Any, reason_code: Any, _props: Any = None) -> None:
        if reason_code != 0:
            log.warning("MQTT connect returned reason_code=%s", reason_code)
            return
        log.info("MQTT connected to %s:%d (prefix=%s)", self._host, self._port, self._prefix)
        self.publish_discovery()
        self.publish_initial_states()
        client.subscribe(f"{self._discovery_prefix}/status", qos=1)
        client.subscribe(self._topic("+/set"), qos=1)

    def _on_message(self, _client: Any, _userdata: Any, msg: Any) -> None:
        topic = str(getattr(msg, "topic", "") or "")
        try:
            payload = (getattr(msg, "payload", b"") or b"").decode("utf-8", errors="replace").strip()
        except Exception:
            payload = ""
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._enqueue_cmd, topic, payload)

    def _enqueue_cmd(self, topic: str, payload: str) -> None:
        try:
            self._cmd_queue.put_nowait((topic, payload))
        except asyncio.QueueFull:
            log.warning("MQTT command queue full; dropping %s", topic)

    async def _resolve_device_id(self) -> str:
        devices = await self._xiaozhi.list_devices()
        if devices:
            self._known_device_id = devices[0]
            return devices[0]
        return self._known_device_id

    def _publish_last_response(
        self,
        text: str,
        *,
        ts: float | None = None,
        request_text: str = "",
        source: str = "voice",
        latency_ms: int | None = None,
        device_id: str = "",
    ) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        iso = _utc_iso(ts)
        attrs: dict[str, Any] = {
            "text": cleaned,
            "source": source,
        }
        if request_text:
            attrs["request_text"] = request_text
        if latency_ms is not None:
            attrs["latency_ms"] = latency_ms
        if device_id:
            attrs["device_id"] = device_id
        self._last_response_ts = iso
        self._last_response_attrs = attrs
        self._publish(self._topic("last_response/state"), iso)
        self._publish(self._topic("last_response/attributes"), json.dumps(attrs))

    async def handle_command(self, topic: str, payload: str) -> None:
        """Process one inbound MQTT message (command or HA birth)."""
        if topic == f"{self._discovery_prefix}/status":
            if payload.lower() == "online":
                log.info("Home Assistant MQTT birth received; re-publishing discovery")
                self.publish_discovery()
                self.publish_initial_states()
            return

        prefix_head = f"{self._prefix}/"
        if not topic.startswith(prefix_head) or not topic.endswith("/set"):
            return
        entity = topic[len(prefix_head) : -len("/set")]
        device_id = await self._resolve_device_id()

        if entity == "state":
            target = payload.strip().lower()
            if target not in VALID_STATES:
                log.warning("MQTT ignoring invalid state %r", payload)
                return
            ok = await self._xiaozhi.set_state(device_id, target)
            if ok:
                self._current_state = target
                self._publish(self._topic("state/state"), target)

        elif entity == "kid_mode":
            enabled = payload.strip().upper() in ("ON", "1", "TRUE")
            _write_bool_file(self._kid_mode_file, enabled)
            self._publish(self._topic("kid_mode/state"), "ON" if enabled else "OFF")
            if device_id:
                await self._xiaozhi.set_toggle(device_id, "kid_mode", enabled)

        elif entity == "smart_mode":
            enabled = payload.strip().upper() in ("ON", "1", "TRUE")
            _write_bool_file(self._smart_mode_file, enabled)
            self._publish(self._topic("smart_mode/state"), "ON" if enabled else "OFF")
            if device_id:
                await self._xiaozhi.set_toggle(device_id, "smart_mode", enabled)

        elif entity == "say":
            text = payload.strip()
            if not text:
                return
            self._publish(self._topic("say/state"), text[:255])
            ok = await self._xiaozhi.say(device_id, text)
            if ok:
                self._publish_last_response(text, source="say", device_id=device_id)

        elif entity == "avatar_skin":
            skin = payload.strip().lower()
            if skin not in VALID_AVATAR_SKINS:
                log.warning("MQTT ignoring invalid avatar_skin %r", payload)
                return
            ok = await self._xiaozhi.mcp_call(
                device_id, "self.robot.set_avatar_skin", {"skin": skin}
            )
            if ok:
                self._avatar_skin = skin
                self._publish(self._topic("avatar_skin/state"), skin)

        elif entity == "volume":
            try:
                vol = max(0, min(100, int(float(payload))))
            except ValueError:
                log.warning("MQTT ignoring invalid volume %r", payload)
                return
            ok = await self._xiaozhi.mcp_call(
                device_id, "self.audio_speaker.set_volume", {"volume": vol}
            )
            if ok:
                self._volume = vol
                self._publish(self._topic("volume/state"), str(vol))

        elif entity == "take_photo":
            await self._xiaozhi.take_photo(device_id, "Describe what you see.")

        elif entity == "abort":
            await self._xiaozhi.abort(device_id)

    def handle_perception_event(self, event: PerceptionEvent) -> None:
        """Project a live PerceptionEvent onto MQTT state topics."""
        if event.device_id and event.device_id != "unknown":
            self._known_device_id = event.device_id

        name = event.name
        data = event.data or {}

        if name == "voice_turn":
            response_text = str(data.get("response_text") or "").strip()
            if response_text:
                self._publish_last_response(
                    response_text,
                    ts=event.ts,
                    request_text=str(data.get("request_text") or "").strip(),
                    source="voice",
                    latency_ms=data.get("latency_ms"),
                    device_id=event.device_id,
                )
        elif name == "state_changed":
            st = str(data.get("state") or "").strip().lower()
            if st in VALID_STATES:
                self._current_state = st
                self._publish(self._topic("state/state"), st)
        elif name == "chat_status":
            if "listening" in data:
                self._publish(
                    self._topic("listening/state"),
                    "ON" if bool(data["listening"]) else "OFF",
                )
        elif name == "face_detected":
            self._publish(self._topic("face_detected/state"), "ON")
        elif name == "face_lost":
            self._publish(self._topic("face_detected/state"), "OFF")
        elif name == "head_pet_started":
            self._publish(self._topic("head_petted/state"), "ON")
        elif name == "head_pet_ended":
            self._publish(self._topic("head_petted/state"), "OFF")

        self._publish(self._topic("last_event/state"), name[:255])
        self._publish(
            self._topic("last_event/attributes"),
            json.dumps(
                {
                    "device_id": event.device_id,
                    "ts": _utc_iso(event.ts),
                    "data": data,
                }
            ),
        )

    async def _event_loop(self) -> None:
        queue = self._state.subscribe()
        try:
            while True:
                event = await queue.get()
                self.handle_perception_event(event)
        finally:
            self._state.unsubscribe(queue)

    async def _command_loop(self) -> None:
        while True:
            topic, payload = await self._cmd_queue.get()
            try:
                await self.handle_command(topic, payload)
            except Exception as exc:
                log.warning("MQTT command %s failed: %s", topic, exc)

    async def _connectivity_poll_loop(self) -> None:
        while True:
            try:
                devices = await self._xiaozhi.list_devices()
                is_conn = bool(devices)
                if devices:
                    self._known_device_id = devices[0]
                if is_conn != self._connected_state:
                    self._connected_state = is_conn
                    self._publish(
                        self._topic("connected/state"),
                        "ON" if is_conn else "OFF",
                    )
                # Keep switch states in sync if toggled from dashboard/voice
                self._publish(
                    self._topic("kid_mode/state"),
                    "ON" if _read_bool_file(self._kid_mode_file, default=False) else "OFF",
                )
                self._publish(
                    self._topic("smart_mode/state"),
                    "ON" if _read_bool_file(self._smart_mode_file, default=False) else "OFF",
                )
            except Exception as exc:
                log.debug("MQTT connectivity poll error: %s", exc)
            await asyncio.sleep(self._poll_interval_sec)

    async def run(self) -> None:
        if not self._host:
            log.info("HA MQTT bridge disabled (DOTTY_MQTT_HOST empty)")
            return
        if self._client_factory is None and paho_mqtt is None:
            log.warning("paho-mqtt not installed; HA MQTT bridge disabled")
            return

        self._loop = asyncio.get_running_loop()
        if self._client_factory is not None:
            client = self._client_factory()
        else:
            client = paho_mqtt.Client(
                callback_api_version=paho_mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"{self._prefix}-ha-bridge",
            )
        self._client = client
        if self._username:
            client.username_pw_set(self._username, self._password or None)
        client.will_set(self._topic("status"), "offline", qos=1, retain=True)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)

        try:
            client.connect_async(self._host, self._port, keepalive=60)
            client.loop_start()
        except Exception as exc:
            log.warning("MQTT initial connect_async failed (%s:%d): %s", self._host, self._port, exc)

        log.info("HA MQTT Discovery bridge started (broker=%s:%d prefix=%s)", self._host, self._port, self._prefix)
        tasks = [
            asyncio.create_task(self._event_loop(), name="ha_mqtt_events"),
            asyncio.create_task(self._command_loop(), name="ha_mqtt_commands"),
            asyncio.create_task(self._connectivity_poll_loop(), name="ha_mqtt_poll"),
        ]
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        finally:
            try:
                self._publish(self._topic("status"), "offline", retain=True, qos=1)
                client.loop_stop()
                client.disconnect()
            except Exception:
                pass
