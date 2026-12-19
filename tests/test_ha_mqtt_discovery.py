"""Unit tests for Home Assistant MQTT Discovery bridge (dotty-behaviour/consumers/ha_mqtt.py)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

REPO_ROOT = Path(__file__).resolve().parent.parent
BEHAVIOUR_DIR = REPO_ROOT / "dotty-behaviour"
if str(BEHAVIOUR_DIR) not in sys.path:
    sys.path.insert(0, str(BEHAVIOUR_DIR))

from consumers.ha_mqtt import HaMqttBridge, build_discovery_payloads  # noqa: E402
from perception import PerceptionEvent, PerceptionState  # noqa: E402


class _FakeMqttClient:
    def __init__(self):
        self.published: list[tuple[str, str, int, bool]] = []
        self.subscribed: list[tuple[str, int]] = []
        self.will: tuple[str, str, int, bool] | None = None
        self.creds: tuple[str, str | None] | None = None
        self.on_connect = None
        self.on_message = None

    def username_pw_set(self, username, password=None):
        self.creds = (username, password)

    def will_set(self, topic, payload, qos=0, retain=False):
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, min_delay=1, max_delay=120):
        pass

    def connect_async(self, host, port, keepalive=60):
        pass

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        pass

    def subscribe(self, topic, qos=0):
        self.subscribed.append((topic, qos))

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, str(payload), qos, retain))

    def latest(self, topic: str) -> str | None:
        for t, p, _q, _r in reversed(self.published):
            if t == topic:
                return p
        return None


def _make_xiaozhi(devices=None):
    xz = AsyncMock()
    xz.list_devices = AsyncMock(return_value=devices if devices is not None else ["aa:bb:cc"])
    xz.set_state = AsyncMock(return_value=True)
    xz.set_toggle = AsyncMock(return_value=True)
    xz.say = AsyncMock(return_value=True)
    xz.mcp_call = AsyncMock(return_value=True)
    xz.take_photo = AsyncMock(return_value=True)
    xz.abort = AsyncMock(return_value=True)
    return xz


def test_discovery_payloads_include_all_14_entities_and_last_response_timestamp():
    payloads = build_discovery_payloads(
        topic_prefix="dotty", discovery_prefix="homeassistant", sw_version="0.3.0"
    )
    by_topic = dict(payloads)
    assert len(payloads) == 14

    expected_topics = {
        "homeassistant/select/dotty_stackchan/state/config",
        "homeassistant/switch/dotty_stackchan/kid_mode/config",
        "homeassistant/switch/dotty_stackchan/smart_mode/config",
        "homeassistant/text/dotty_stackchan/say/config",
        "homeassistant/select/dotty_stackchan/avatar_skin/config",
        "homeassistant/number/dotty_stackchan/volume/config",
        "homeassistant/button/dotty_stackchan/take_photo/config",
        "homeassistant/button/dotty_stackchan/abort/config",
        "homeassistant/binary_sensor/dotty_stackchan/connected/config",
        "homeassistant/binary_sensor/dotty_stackchan/listening/config",
        "homeassistant/binary_sensor/dotty_stackchan/face_detected/config",
        "homeassistant/binary_sensor/dotty_stackchan/head_petted/config",
        "homeassistant/sensor/dotty_stackchan/last_event/config",
        "homeassistant/sensor/dotty_stackchan/last_response/config",
    }
    assert set(by_topic.keys()) == expected_topics

    lr = by_topic["homeassistant/sensor/dotty_stackchan/last_response/config"]
    assert lr["device_class"] == "timestamp"
    assert lr["state_topic"] == "dotty/last_response/state"
    assert lr["json_attributes_topic"] == "dotty/last_response/attributes"
    assert lr["availability_topic"] == "dotty/status"
    assert lr["device"]["identifiers"] == ["dotty_stackchan"]


def test_voice_turn_and_perception_events_update_mqtt_sensors(tmp_path):
    client = _FakeMqttClient()
    bridge = HaMqttBridge(
        PerceptionState(),
        _make_xiaozhi(),
        host="core-mosquitto",
        kid_mode_file=tmp_path / "kid-mode",
        smart_mode_file=tmp_path / "smart-mode",
        client_factory=lambda: client,
    )
    bridge._client = client

    # voice_turn updates last_response timestamp + text attribute
    bridge.handle_perception_event(
        PerceptionEvent(
            device_id="44:1b:f6:e5:56:14",
            name="voice_turn",
            data={
                "request_text": "Tell me a joke",
                "response_text": "😊 Why did the robot cross the road? To recharge!",
                "latency_ms": 842,
            },
            ts=1766160000.0,
        )
    )
    ts_state = client.latest("dotty/last_response/state")
    assert ts_state is not None and ts_state.endswith("+00:00")
    attrs = json.loads(client.latest("dotty/last_response/attributes") or "{}")
    assert attrs["text"] == "😊 Why did the robot cross the road? To recharge!"
    assert attrs["request_text"] == "Tell me a joke"
    assert attrs["source"] == "voice"
    assert attrs["latency_ms"] == 842

    # state_changed, chat_status, face_detected, head_pet_started
    bridge.handle_perception_event(
        PerceptionEvent(device_id="44:1b", name="state_changed", data={"state": "sleep"}, ts=1.0)
    )
    assert client.latest("dotty/state/state") == "sleep"

    bridge.handle_perception_event(
        PerceptionEvent(device_id="44:1b", name="chat_status", data={"listening": True}, ts=2.0)
    )
    assert client.latest("dotty/listening/state") == "ON"

    bridge.handle_perception_event(
        PerceptionEvent(device_id="44:1b", name="face_detected", data={}, ts=3.0)
    )
    assert client.latest("dotty/face_detected/state") == "ON"

    bridge.handle_perception_event(
        PerceptionEvent(device_id="44:1b", name="head_pet_started", data={}, ts=4.0)
    )
    assert client.latest("dotty/head_petted/state") == "ON"
    assert client.latest("dotty/last_event/state") == "head_pet_started"


def test_inbound_mqtt_commands_dispatch_to_xiaozhi_and_sync_toggles(tmp_path):
    client = _FakeMqttClient()
    xz = _make_xiaozhi(["dev-1"])
    kid_file = tmp_path / "kid-mode"
    smart_file = tmp_path / "smart-mode"
    bridge = HaMqttBridge(
        PerceptionState(),
        xz,
        host="core-mosquitto",
        kid_mode_file=kid_file,
        smart_mode_file=smart_file,
        client_factory=lambda: client,
    )
    bridge._client = client

    async def _run():
        await bridge.handle_command("dotty/state/set", "sleep")
        await bridge.handle_command("dotty/kid_mode/set", "ON")
        await bridge.handle_command("dotty/smart_mode/set", "ON")
        await bridge.handle_command("dotty/say/set", "Hello from Home Assistant!")
        await bridge.handle_command("dotty/avatar_skin/set", "visor")
        await bridge.handle_command("dotty/volume/set", "85")
        await bridge.handle_command("dotty/take_photo/set", "PRESS")
        await bridge.handle_command("dotty/abort/set", "PRESS")

    asyncio.run(_run())

    xz.set_state.assert_awaited_once_with("dev-1", "sleep")
    assert kid_file.read_text(encoding="utf-8").strip() == "true"
    assert smart_file.read_text(encoding="utf-8").strip() == "true"
    xz.set_toggle.assert_any_await("dev-1", "kid_mode", True)
    xz.set_toggle.assert_any_await("dev-1", "smart_mode", True)
    xz.say.assert_awaited_once_with("dev-1", "Hello from Home Assistant!")
    xz.mcp_call.assert_any_await("dev-1", "self.robot.set_avatar_skin", {"skin": "visor"})
    xz.mcp_call.assert_any_await("dev-1", "self.audio_speaker.set_volume", {"volume": 85})
    xz.take_photo.assert_awaited_once_with("dev-1", "Describe what you see.")
    xz.abort.assert_awaited_once_with("dev-1")

    # say also updates last_response timestamp + text attribute
    attrs = json.loads(client.latest("dotty/last_response/attributes") or "{}")
    assert attrs["text"] == "Hello from Home Assistant!"
    assert attrs["source"] == "say"


def test_ha_birth_message_republishes_discovery(tmp_path):
    client = _FakeMqttClient()
    bridge = HaMqttBridge(
        PerceptionState(),
        _make_xiaozhi(),
        host="core-mosquitto",
        kid_mode_file=tmp_path / "kid-mode",
        smart_mode_file=tmp_path / "smart-mode",
        client_factory=lambda: client,
    )
    bridge._client = client

    asyncio.run(bridge.handle_command("homeassistant/status", "online"))
    discovery_topics = [t for t, *_ in client.published if t.startswith("homeassistant/") and t.endswith("/config")]
    assert len(discovery_topics) == 14
    assert client.latest("dotty/status") == "online"
