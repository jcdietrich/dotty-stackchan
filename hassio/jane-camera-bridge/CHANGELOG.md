# Changelog

## 0.1.2

- Preserve explicit `mqtt_port` (e.g., `8883` for TLS) when `mqtt_host` is left blank for Supervisor auto-discovery.

## 0.1.1

- Log the MQTT error message, target `host:port`, `username`, and `tls` flag on disconnect (never the password) for faster troubleshooting.

## 0.1.0

- Initial release of Jane MQTT Camera Bridge (standalone HAOS App and Docker container, independent of Dotty).
- Bi-directional MQTT control for Tapo presets, directional nudges (with settle-and-capture), and on-demand stills.
- Fail-closed Tapo privacy mode, global kill switch, per-camera serialization, rate limiting, and post-move motion-echo suppression.
- Throttled ambient motion/person stills with atomic JSON + base64 JPEG payloads.
