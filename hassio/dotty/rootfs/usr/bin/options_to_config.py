#!/usr/bin/env python3
"""Translate Home Assistant App /data/options.json into /data/dotty/.env and .config.yaml."""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

DEFAULT_TZ = "America/Toronto"
DEFAULT_PIPER_VOICE = "en_US-bobby-medium"
_PIPER_VOICE_RE = re.compile(r"^[a-z]{2,3}_[A-Z]{2}-[A-Za-z0-9_]+-(x_low|low|medium|high)$")


def _sanitize_env_value(value: str) -> str:
    """Reject newlines and shell-quote a value for safe bash `source`."""
    cleaned = str(value).replace("\r", "").replace("\n", "")
    return shlex.quote(cleaned)


def _write_atomic_0600(target: Path, content: str) -> None:
    """Write text atomically with mode 0600."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        os.chmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, target)
        os.chmod(target, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _read_s6_env(name: str, env_override: str | None = None) -> str:
    val = os.environ.get(name, "").strip()
    if val:
        return val
    s6_path = Path(
        os.environ.get(env_override, f"/run/s6/container_environment/{name}")
        if env_override
        else f"/run/s6/container_environment/{name}"
    )
    if s6_path.exists():
        try:
            return s6_path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def _resolve_timezone(options: dict[str, Any]) -> tuple[str, int]:
    tz_name = str(options.get("timezone") or "").strip()
    if not tz_name:
        tz_name = _read_s6_env("TZ", "S6_TZ_PATH") or DEFAULT_TZ
    try:
        zone = ZoneInfo(tz_name)
        offset = datetime.now(zone).utcoffset()
        hours = int(round(offset.total_seconds() / 3600)) if offset is not None else 0
    except Exception:
        print(f"WARNING: Unknown timezone {tz_name!r}; falling back to {DEFAULT_TZ}", file=sys.stderr)
        tz_name = DEFAULT_TZ
        zone = ZoneInfo(tz_name)
        offset = datetime.now(zone).utcoffset()
        hours = int(round(offset.total_seconds() / 3600)) if offset is not None else 0
    return tz_name, hours


def _fetch_supervisor_lan_ip(supervisor_token: str) -> str:
    """Query HA Supervisor /network/info for the primary IPv4 address."""
    if not supervisor_token:
        return ""
    url = os.environ.get("SUPERVISOR_NETWORK_URL", "http://supervisor/network/info")
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {supervisor_token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"WARNING: Supervisor network lookup failed: {exc}", file=sys.stderr)
        return ""

    interfaces = (payload.get("data") or {}).get("interfaces") or []
    # Prefer primary enabled interface with an IPv4 address
    interfaces_sorted = sorted(
        interfaces,
        key=lambda iface: (not bool(iface.get("primary")), not bool(iface.get("connected"))),
    )
    for iface in interfaces_sorted:
        addrs = (iface.get("ipv4") or {}).get("address") or []
        for addr in addrs:
            ip = str(addr).split("/", 1)[0].strip()
            if ip and not ip.startswith("127.") and not ip.startswith("172.30."):
                return ip
    return ""


def _get_or_create_secret(path: Path) -> str:
    if path.is_file():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    generated = secrets.token_urlsafe(32)
    _write_atomic_0600(path, generated + "\n")
    return generated


def _fetch_supervisor_mqtt(supervisor_token: str) -> dict[str, Any]:
    """Query HAOS Supervisor /services/mqtt for core_mosquitto connection details."""
    if not supervisor_token:
        return {}
    try:
        req = urllib.request.Request(
            "http://supervisor/services/mqtt",
            headers={"Authorization": f"Bearer {supervisor_token}"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data") or {}
        if isinstance(data, dict) and data.get("host"):
            return data
    except Exception as exc:
        print(f"WARNING: Supervisor MQTT discovery failed: {exc}", file=sys.stderr)
    return {}


def _build_xiaozhi_config(
    *,
    host_ip: str,
    tz_offset: int,
    wyoming_asr_host: str,
    wyoming_asr_port: int,
    wyoming_tts_host: str,
    wyoming_tts_port: int,
    wyoming_tts_voice: str,
    llm_url: str,
    llm_api_key: str,
    llm_model: str,
    persona: str,
) -> dict[str, Any]:
    persona_rel = persona if "/" in persona else f"personas/{persona}"
    return {
        "prompt": "",
        "prompt_template": "",
        "server": {
            "ip": "0.0.0.0",
            "port": 8000,
            "http_port": 8003,
            "websocket": f"ws://{host_ip}:8000/xiaozhi/v1/",
            "vision_explain": f"http://{host_ip}:8090/api/vision/explain",
            "timezone_offset": tz_offset,
        },
        "log": {"log_level": "INFO"},
        "delete_audio": True,
        "end_prompt": {"enable": False},
        "selected_module": {
            "VAD": "SileroOnnx",
            "ASR": "Wyoming",
            "LLM": "OpenAICompat",
            "TTS": "Wyoming",
            "Memory": "nomem",
            "Intent": "nointent",
        },
        "VAD": {
            "SileroOnnx": {
                "type": "silero_onnx",
                "threshold": 0.5,
                "threshold_low": 0.3,
                "model_dir": "models/silero-vad",
                "min_silence_duration_ms": 600,
                "min_speech_duration_ms": 250,
            }
        },
        "ASR": {
            "Wyoming": {
                "type": "wyoming_asr",
                "host": wyoming_asr_host,
                "port": wyoming_asr_port,
                "language": "en",
                "output_dir": "tmp/",
            },
        },
        "TTS": {
            "Wyoming": {
                "type": "wyoming_tts",
                "host": wyoming_tts_host,
                "port": wyoming_tts_port,
                "voice": wyoming_tts_voice,
                "output_dir": "tmp/",
            },
        },
        "LLM": {
            "OpenAICompat": {
                "type": "openai_compat",
                "url": llm_url,
                "api_key": llm_api_key or "dotty",
                "model": llm_model,
                "persona_file": persona_rel,
                "max_tokens": 2048,
                "temperature": 0.7,
                "timeout": 60,
            }
        },
    }


def convert_options(
    options_path: Path,
    data_dir: Path,
    share_dir: Path,
) -> tuple[Path, Path]:
    options: dict[str, Any] = {}
    if options_path.is_file():
        try:
            loaded = json.loads(options_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                options = loaded
        except Exception as exc:
            print(f"WARNING: Failed reading {options_path}: {exc}", file=sys.stderr)

    tz_name, tz_offset = _resolve_timezone(options)
    supervisor_token = _read_s6_env("SUPERVISOR_TOKEN", "S6_SUPERVISOR_TOKEN_PATH")

    host_ip = str(options.get("host_ip") or "").strip()
    if not host_ip:
        host_ip = _fetch_supervisor_lan_ip(supervisor_token)
    if not host_ip:
        print(
            "WARNING: host_ip unset and Supervisor IP lookup unavailable; falling back to 127.0.0.1",
            file=sys.stderr,
        )
        host_ip = "127.0.0.1"

    legacy_asr = str(options.get("asr_module") or "").strip()
    if legacy_asr and legacy_asr != "Wyoming":
        print(
            f"WARNING: Legacy asr_module={legacy_asr!r} is deprecated in v0.2.0; "
            "coercing to Wyoming (core-whisper).",
            file=sys.stderr,
        )
    legacy_tts = str(options.get("tts_module") or "").strip()
    if legacy_tts and legacy_tts != "Wyoming":
        print(
            f"WARNING: Legacy tts_module={legacy_tts!r} is deprecated in v0.2.0; "
            "coercing to Wyoming (core-piper).",
            file=sys.stderr,
        )

    wyoming_asr_host = str(options.get("wyoming_asr_host") or "core-whisper").strip() or "core-whisper"
    try:
        wyoming_asr_port = int(options.get("wyoming_asr_port") or 10300)
        if not (1 <= wyoming_asr_port <= 65535):
            wyoming_asr_port = 10300
    except (TypeError, ValueError):
        wyoming_asr_port = 10300

    wyoming_tts_host = str(options.get("wyoming_tts_host") or "core-piper").strip() or "core-piper"
    try:
        wyoming_tts_port = int(options.get("wyoming_tts_port") or 10200)
        if not (1 <= wyoming_tts_port <= 65535):
            wyoming_tts_port = 10200
    except (TypeError, ValueError):
        wyoming_tts_port = 10200

    wyoming_tts_voice = (
        str(options.get("wyoming_tts_voice") or options.get("piper_voice") or DEFAULT_PIPER_VOICE).strip()
        or DEFAULT_PIPER_VOICE
    )
    if not _PIPER_VOICE_RE.match(wyoming_tts_voice):
        print(
            f"WARNING: Invalid wyoming_tts_voice {wyoming_tts_voice!r}; falling back to {DEFAULT_PIPER_VOICE}",
            file=sys.stderr,
        )
        wyoming_tts_voice = DEFAULT_PIPER_VOICE

    mqtt_enabled = bool(options.get("mqtt_enabled", True))
    mqtt_host = str(options.get("mqtt_host") or "").strip()
    try:
        mqtt_port = int(options.get("mqtt_port") or 1883)
        if not (1 <= mqtt_port <= 65535):
            mqtt_port = 1883
    except (TypeError, ValueError):
        mqtt_port = 1883
    mqtt_username = str(options.get("mqtt_username") or "").strip()
    mqtt_password = str(options.get("mqtt_password") or "").strip()
    mqtt_topic_prefix = str(options.get("mqtt_topic_prefix") or "dotty").strip().strip("/") or "dotty"
    mqtt_discovery_prefix = (
        str(options.get("mqtt_discovery_prefix") or "homeassistant").strip().strip("/")
        or "homeassistant"
    )
    if mqtt_enabled and not mqtt_host:
        sup_mqtt = _fetch_supervisor_mqtt(supervisor_token)
        if sup_mqtt:
            mqtt_host = str(sup_mqtt.get("host") or "").strip()
            if sup_mqtt.get("port"):
                try:
                    mqtt_port = int(sup_mqtt["port"])
                except (TypeError, ValueError):
                    pass
            if not mqtt_username:
                mqtt_username = str(sup_mqtt.get("username") or "").strip()
            if not mqtt_password:
                mqtt_password = str(sup_mqtt.get("password") or "").strip()
        if not mqtt_host:
            mqtt_host = "core-mosquitto"

    llm_url = str(options.get("llm_url") or f"http://{host_ip}:11434/v1").strip()
    llm_api_key = str(options.get("llm_api_key") or "").strip()
    llm_model = str(options.get("llm_model") or "dotty").strip()
    persona = str(options.get("persona") or "dotty_voice.md").strip()

    narrative_llm_url = str(options.get("narrative_llm_url") or "").strip()
    narrative_model = str(options.get("narrative_model") or "").strip() or llm_model
    openrouter_api_key = str(options.get("openrouter_api_key") or "").strip()
    vision_api_key = str(options.get("vision_api_key") or "").strip()
    repo_url = str(options.get("repo_url") or "").strip()

    secrets_dir = data_dir / "secrets"
    secrets_dir.mkdir(parents=True, exist_ok=True)
    state_dir = data_dir / "state"
    logs_dir = data_dir / "logs"

    admin_token = str(options.get("admin_token") or "").strip()
    if not admin_token:
        admin_token = _get_or_create_secret(secrets_dir / ".admin_token")
    csrf_secret = _get_or_create_secret(secrets_dir / ".csrf_secret")

    has_vision_key = bool(vision_api_key or openrouter_api_key)
    has_narrative = bool(narrative_llm_url)

    env_map: dict[str, str] = {
        "TZ": tz_name,
        "PORT": "8081",
        "DOTTY_BRIDGE_HOST": "0.0.0.0",
        "DOTTY_BEHAVIOUR_HOST": "0.0.0.0",
        "DOTTY_BEHAVIOUR_PORT": "8090",
        "XIAOZHI_HOST": "127.0.0.1",
        "XIAOZHI_OTA_PORT": "8003",
        "XIAOZHI_WS_PORT": "8000",
        "VISION_BRIDGE_URL": "http://127.0.0.1:8090",
        "DOTTY_BEHAVIOUR_URL": "http://127.0.0.1:8090",
        "DOTTY_PUBLIC_HOST": host_ip,
        "DOTTY_TRUSTED_INGRESS_PROXY": "172.30.32.2",
        "DOTTY_STATE_DIR": str(state_dir),
        "CONVO_LOG_DIR": str(logs_dir),
        "DOTTY_SECRETS_DIR": str(secrets_dir),
        "DOTTY_KID_MODE_STATE": str(state_dir / "kid-mode"),
        "DOTTY_SMART_MODE_STATE": str(state_dir / "smart-mode"),
        "HOUSEHOLD_YAML_PATH": str(state_dir / "household.yaml"),
        "GREETER_STATE_PATH": str(state_dir / "greeter_state.json"),
        "VOICE_MEMORY_DB": str(state_dir / "brain.db"),
        "PURR_AUDIO_PATH": "/var/lib/dotty-behaviour/assets/purr.opus",
        "DOTTY_PLAY_ASSET_ROOTS": (
            "/opt/xiaozhi-esp32-server/config/assets:"
            "/var/lib/dotty-behaviour/assets:"
            "/app/songs"
        ),
        "DOTTY_ADMIN_TOKEN": admin_token,
        "DOTTY_CSRF_SECRET": csrf_secret,
        "DOTTY_REPO_URL": repo_url,
        "DOTTY_ASR_MODULE": "Wyoming",
        "DOTTY_TTS_MODULE": "Wyoming",
        "WYOMING_ASR_HOST": wyoming_asr_host,
        "WYOMING_ASR_PORT": str(wyoming_asr_port),
        "WYOMING_TTS_HOST": wyoming_tts_host,
        "WYOMING_TTS_PORT": str(wyoming_tts_port),
        "WYOMING_TTS_VOICE": wyoming_tts_voice,
        "DOTTY_MQTT_ENABLED": "1" if mqtt_enabled else "0",
        "DOTTY_MQTT_HOST": mqtt_host,
        "DOTTY_MQTT_PORT": str(mqtt_port),
        "DOTTY_MQTT_USERNAME": mqtt_username,
        "DOTTY_MQTT_PASSWORD": mqtt_password,
        "DOTTY_MQTT_TOPIC_PREFIX": mqtt_topic_prefix,
        "DOTTY_MQTT_DISCOVERY_PREFIX": mqtt_discovery_prefix,
        "PERSONA": Path(persona).stem,
        "NARRATIVE_LLM_URL": narrative_llm_url,
        "NARRATIVE_MODEL": narrative_model,
        "IDLE_PHOTOGRAPHER_ENABLED": "1" if has_vision_key else "0",
        "DREAMER_ENABLED": "1" if has_narrative else "0",
        "DANCE_REFLECTOR_ENABLED": "1" if has_narrative else "0",
    }
    if llm_api_key:
        env_map["NARRATIVE_API_KEY"] = llm_api_key
    if openrouter_api_key:
        env_map["OPENROUTER_API_KEY"] = openrouter_api_key
    if vision_api_key:
        env_map["VISION_API_KEY"] = vision_api_key

    env_lines = ["# Auto-generated by Dotty HAOS App Init"]
    for key, val in env_map.items():
        env_lines.append(f"{key}={_sanitize_env_value(val)}")

    extra_env_path = data_dir / ".env.extra"
    if extra_env_path.is_file():
        try:
            extra_lines = [
                line.strip()
                for line in extra_env_path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
            if extra_lines:
                env_lines.append("# Persistent overrides from /data/dotty/.env.extra")
                env_lines.extend(extra_lines)
        except OSError as exc:
            print(f"WARNING: Could not read {extra_env_path}: {exc}", file=sys.stderr)

    env_path = data_dir / ".env"
    _write_atomic_0600(env_path, "\n".join(env_lines) + "\n")

    config_path = data_dir / ".config.yaml"
    share_override = share_dir / ".config.yaml"
    override_applied = False
    if share_override.is_file():
        try:
            raw_override = share_override.read_text(encoding="utf-8")
            parsed = yaml.safe_load(raw_override)
            if not isinstance(parsed, dict):
                raise ValueError("top-level YAML must be a mapping")
            print(
                f"WARNING: Using custom Xiaozhi config override from {share_override}; "
                "HA App UI options for Xiaozhi are ignored.",
                file=sys.stderr,
            )
            _write_atomic_0600(config_path, raw_override)
            override_applied = True
        except Exception as exc:
            print(
                f"WARNING: Invalid YAML in {share_override} ({exc}); "
                "falling back to generated config.",
                file=sys.stderr,
            )

    if not override_applied:
        cfg_dict = _build_xiaozhi_config(
            host_ip=host_ip,
            tz_offset=tz_offset,
            wyoming_asr_host=wyoming_asr_host,
            wyoming_asr_port=wyoming_asr_port,
            wyoming_tts_host=wyoming_tts_host,
            wyoming_tts_port=wyoming_tts_port,
            wyoming_tts_voice=wyoming_tts_voice,
            llm_url=llm_url,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
            persona=persona,
        )
        _write_atomic_0600(config_path, yaml.safe_dump(cfg_dict, sort_keys=False))

    return env_path, config_path


def main() -> None:
    options_path = Path(os.environ.get("OPTIONS_PATH", "/data/options.json"))
    data_dir = Path(os.environ.get("DOTTY_DATA_DIR", "/data/dotty"))
    share_dir = Path(os.environ.get("DOTTY_SHARE_DIR", "/share/dotty"))
    env_path, config_path = convert_options(options_path, data_dir, share_dir)
    print(f"Generated {env_path} and {config_path}")


if __name__ == "__main__":
    main()
