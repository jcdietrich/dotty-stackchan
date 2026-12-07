"""Entrypoint for the standalone Home Assistant <-> MQTT camera bridge."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from .ambient import MotionStillConsumer
from .config import BridgeConfig, load_config
from .engine import CameraEngine
from .ha_client import HAClient
from .mqtt_transport import MqttTransport
from .state_tracker import HAStateTracker

logger = logging.getLogger(__name__)


async def run_bridge(config: BridgeConfig) -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    ha_client = HAClient(config.home_assistant, timeout=config.timing.ha_timeout_seconds)

    transport: MqttTransport
    tracker: HAStateTracker
    engine: CameraEngine
    ambient: MotionStillConsumer

    ambient_tasks: set[asyncio.Task[None]] = set()

    async def on_state_change(camera_id: str) -> None:
        await transport.publish_state(tracker.snapshot(camera_id))

    async def _run_ambient_safe(camera_id: str, trigger_kind: str) -> None:
        try:
            await ambient.handle_motion_event(camera_id, trigger_kind)
        except Exception:
            logger.exception("Unhandled error in ambient motion handler for %s", camera_id)

    async def on_motion_event(camera_id: str, trigger_kind: str) -> None:
        task = asyncio.create_task(_run_ambient_safe(camera_id, trigger_kind))
        ambient_tasks.add(task)
        task.add_done_callback(ambient_tasks.discard)

    async def on_mqtt_connected() -> None:
        for cam in config.cameras:
            await transport.publish_state(tracker.snapshot(cam.camera_id))

    async def on_command(camera_id: str, payload: bytes) -> None:
        await engine.handle_raw_command(camera_id, payload)

    transport = MqttTransport(
        config.mqtt,
        on_command=on_command,
        on_connected=on_mqtt_connected,
    )
    tracker = HAStateTracker(
        config,
        on_state_change=on_state_change,
        on_motion_event=on_motion_event,
    )
    engine = CameraEngine(
        config,
        tracker,
        ha_client,
        publish_still=transport.publish_still,
        publish_error=transport.publish_error,
    )
    ambient = MotionStillConsumer(
        config,
        tracker,
        engine,
        ha_client,
        publish_still=transport.publish_still,
    )

    ws_task = asyncio.create_task(tracker.run_forever(ha_client, stop_event))
    mqtt_task = asyncio.create_task(transport.run_forever(stop_event))

    try:
        await stop_event.wait()
    finally:
        logger.info("Shutting down camera bridge; marking cameras offline")
        ws_task.cancel()
        await asyncio.gather(ws_task, return_exceptions=True)
        await tracker.handle_disconnect()
        mqtt_task.cancel()
        await asyncio.gather(mqtt_task, return_exceptions=True)
        if ambient_tasks:
            await asyncio.gather(*list(ambient_tasks), return_exceptions=True)
        await transport.drain_tasks()
        await ha_client.aclose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Jane Home Assistant <-> MQTT Camera Bridge")
    parser.add_argument(
        "--config",
        default=os.environ.get("CAMERA_BRIDGE_CONFIG", "/data/camera-bridge.yaml"),
        help="Path to bridge YAML configuration file",
    )
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate configuration and exit without connecting",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO"),
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    cfg_path = Path(args.config)
    config = load_config(cfg_path)
    if args.check_config:
        logger.info(
            "Config valid: %d camera(s) configured (%s)",
            len(config.cameras),
            ", ".join(c.camera_id for c in config.cameras),
        )
        return 0

    asyncio.run(run_bridge(config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
