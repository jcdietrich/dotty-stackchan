# Jane MQTT Camera Bridge

Lightweight standalone Home Assistant ↔ MQTT bridge giving Jane camera positioning agency (presets, directional nudges with settle-and-capture, on-demand stills) and throttled motion/person stills across multiple Tapo cameras, with **zero dependency on Dotty**.

## Standalone Docker Quickstart

```bash
docker build -t jane-camera-bridge hassio/jane-camera-bridge/

docker run --rm \
  -e HA_URL="http://192.168.1.50:8123/api" \
  -e HA_TOKEN="<ha-long-lived-token>" \
  -e MQTT_PASSWORD="<camera-bridge-mqtt-password>" \
  -e CAMERA_BRIDGE_CONFIG="/config/camera-bridge.yaml" \
  -v "$PWD/camera-bridge.yaml:/config/camera-bridge.yaml:ro" \
  jane-camera-bridge
```

See [DOCS.md](./DOCS.md) for the MQTT topic contract, Mosquitto ACL setup (`mosquitto.acl.example`), and Home Assistant App installation.
