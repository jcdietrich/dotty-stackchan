#!/usr/bin/env bash
set -euo pipefail

# Standalone Docker mode: pass CAMERA_BRIDGE_CONFIG (or mount /config/camera-bridge.yaml)
if [[ -n "${CAMERA_BRIDGE_CONFIG:-}" && -f "${CAMERA_BRIDGE_CONFIG}" ]]; then
  exec python -m camera_bridge.main --config "${CAMERA_BRIDGE_CONFIG}"
fi

# HAOS App mode: translate /data/options.json (or Supervisor /addons/self/info) into non-secret YAML
if [[ -f /data/options.json || -n "${SUPERVISOR_TOKEN:-}" ]]; then
  RUNTIME_YAML="/tmp/camera-bridge.yaml"
  MQTT_PASSWORD="$(python -c '
from pathlib import Path
from camera_bridge.haos_options import write_runtime_config_from_haos
pw = write_runtime_config_from_haos(Path("/data/options.json"), Path("/tmp/camera-bridge.yaml"))
print(pw, end="")
')"
  export MQTT_PASSWORD
  exec python -m camera_bridge.main --config "${RUNTIME_YAML}"
fi

echo "Error: neither CAMERA_BRIDGE_CONFIG nor /data/options.json found." >&2
exit 1
