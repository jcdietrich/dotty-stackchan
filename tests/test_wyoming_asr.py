"""Unit tests for custom-providers/asr/wyoming_asr.py and HAOS Wyoming config."""

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WYOMING_PATH = REPO_ROOT / "custom-providers" / "asr" / "wyoming_asr.py"
OPTIONS_SCRIPT = REPO_ROOT / "hassio" / "dotty" / "rootfs" / "usr" / "bin" / "options_to_config.py"


def _load_wyoming_module():
    """Import wyoming_asr.py with lightweight stubs for xiaozhi-server internals."""
    config_mod = types.ModuleType("config")
    logger_mod = types.ModuleType("config.logger")

    class _DummyLogger:
        def bind(self, **_kw):
            return self

        def info(self, *_a, **_kw):
            pass

        def warning(self, *_a, **_kw):
            pass

        def error(self, *_a, **_kw):
            pass

    logger_mod.setup_logging = lambda: _DummyLogger()
    config_mod.logger = logger_mod

    core_mod = types.ModuleType("core")
    providers_mod = types.ModuleType("core.providers")
    asr_mod = types.ModuleType("core.providers.asr")
    base_mod = types.ModuleType("core.providers.asr.base")
    dto_pkg = types.ModuleType("core.providers.asr.dto")
    dto_mod = types.ModuleType("core.providers.asr.dto.dto")

    class _ASRProviderBase:
        def __init__(self):
            pass

    class _InterfaceType:
        LOCAL = "local"

    base_mod.ASRProviderBase = _ASRProviderBase
    dto_mod.InterfaceType = _InterfaceType

    saved = {}
    stubs = {
        "config": config_mod,
        "config.logger": logger_mod,
        "core": core_mod,
        "core.providers": providers_mod,
        "core.providers.asr": asr_mod,
        "core.providers.asr.base": base_mod,
        "core.providers.asr.dto": dto_pkg,
        "core.providers.asr.dto.dto": dto_mod,
    }
    for name, mod in stubs.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    try:
        spec = importlib.util.spec_from_file_location("wyoming_asr_test", WYOMING_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for name, prev in saved.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


def _load_options_module():
    spec = importlib.util.spec_from_file_location("options_to_config_wyoming", OPTIONS_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_wyoming_asr_transcribe_roundtrip():
    wyoming = _load_wyoming_module()
    received = {"events": [], "pcm": bytearray()}

    async def _run():
        async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            while True:
                ev = await wyoming._read_event(reader)
                if ev is None:
                    break
                ev_type, ev_data, payload = ev
                received["events"].append((ev_type, ev_data))
                if ev_type == "audio-chunk":
                    received["pcm"].extend(payload)
                elif ev_type == "audio-stop":
                    await wyoming._send_event(
                        writer, "transcript", {"text": "  hello dotty  "}
                    )
                    break
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            provider = wyoming.ASRProvider(
                {"host": "127.0.0.1", "port": port, "language": "en"},
                delete_audio_file=True,
            )
            pcm = b"\x01\x02" * 20000  # 40000 bytes -> 2 audio-chunks
            artifacts = types.SimpleNamespace(pcm_bytes=pcm, file_path="/tmp/test.wav")
            text, path = await provider.speech_to_text([], "sess-1", artifacts=artifacts)
            assert text == {"content": "hello dotty"}
            assert path == "/tmp/test.wav"
            assert bytes(received["pcm"]) == pcm
            types_seen = [t for t, _ in received["events"]]
            assert types_seen == [
                "transcribe",
                "audio-start",
                "audio-chunk",
                "audio-chunk",
                "audio-stop",
            ]
            assert received["events"][0][1] == {"language": "en"}

    asyncio.run(_run())


def test_wyoming_asr_empty_artifacts_returns_empty():
    wyoming = _load_wyoming_module()
    provider = wyoming.ASRProvider({"host": "127.0.0.1", "port": 1}, delete_audio_file=True)
    text, path = asyncio.run(provider.speech_to_text([], "sess-2", artifacts=None))
    assert text == ""
    assert path is None


def test_options_to_config_wyoming(tmp_path):
    mod = _load_options_module()
    options_file = tmp_path / "options.json"
    options_file.write_text(
        json.dumps(
            {
                "host_ip": "192.168.86.29",
                "asr_module": "Wyoming",
                "wyoming_asr_host": "core-whisper",
                "wyoming_asr_port": 10300,
            }
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    share_dir = tmp_path / "share"
    data_dir.mkdir()
    share_dir.mkdir()

    env_path, cfg_path = mod.convert_options(options_file, data_dir, share_dir)
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    assert cfg["selected_module"]["ASR"] == "Wyoming"
    assert cfg["ASR"]["Wyoming"]["type"] == "wyoming_asr"
    assert cfg["ASR"]["Wyoming"]["host"] == "core-whisper"
    assert cfg["ASR"]["Wyoming"]["port"] == 10300
    assert "DOTTY_ASR_MODULE=Wyoming" in env_path.read_text(encoding="utf-8")
