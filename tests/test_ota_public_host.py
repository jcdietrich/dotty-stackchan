"""Tests for DOTTY_PUBLIC_HOST override in custom-providers/xiaozhi-patches/ota_handler.py."""

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
OTA_PATH = REPO_ROOT / "custom-providers" / "xiaozhi-patches" / "ota_handler.py"


def _load_ota_module(monkeypatch, fallback_ip: str = "172.30.32.9"):
    """Load ota_handler.py with lightweight stubs for aiohttp and core.*."""
    fake_aiohttp = types.ModuleType("aiohttp")

    class _FakeResponse:
        def __init__(self, text="", content_type="application/json", status=200):
            self.text = text
            self.content_type = content_type
            self.status = status

    fake_aiohttp.web = types.SimpleNamespace(Response=_FakeResponse, FileResponse=_FakeResponse)
    monkeypatch.setitem(sys.modules, "aiohttp", fake_aiohttp)

    fake_base = types.ModuleType("core.api.base_handler")

    class _FakeBaseHandler:
        def __init__(self, config):
            self.config = config
            self.logger = _DummyLogger()

        def _add_cors_headers(self, response):
            pass

    fake_base.BaseHandler = _FakeBaseHandler
    fake_core = types.ModuleType("core")
    fake_core.__path__ = []
    fake_core_api = types.ModuleType("core.api")
    fake_core_api.__path__ = []
    fake_core_utils = types.ModuleType("core.utils")
    fake_core_utils.__path__ = []
    fake_core_auth = types.ModuleType("core.auth")
    fake_core_auth.AuthManager = type("AuthManager", (), {"__init__": lambda self, *a, **kw: None})
    monkeypatch.setitem(sys.modules, "core", fake_core)
    monkeypatch.setitem(sys.modules, "core.api", fake_core_api)
    monkeypatch.setitem(sys.modules, "core.api.base_handler", fake_base)
    monkeypatch.setitem(sys.modules, "core.auth", fake_core_auth)

    fake_util = types.ModuleType("core.utils.util")
    fake_util.get_local_ip = lambda: fallback_ip
    monkeypatch.setitem(sys.modules, "core.utils", fake_core_utils)
    monkeypatch.setitem(sys.modules, "core.utils.util", fake_util)

    spec = importlib.util.spec_from_file_location("test_ota_handler_mod", OTA_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class _DummyLogger:
    def bind(self, **kwargs):
        return self

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def error(self, msg):
        pass


class _DummyRequest:
    method = "POST"

    def __init__(self, headers, body="{}"):
        self.headers = headers
        self._body = body

    async def text(self):
        return self._body


def test_ota_handler_prefers_dotty_public_host(monkeypatch, tmp_path):
    mod = _load_ota_module(monkeypatch, fallback_ip="172.30.32.9")
    monkeypatch.setenv("DOTTY_PUBLIC_HOST", "192.168.86.199")
    monkeypatch.chdir(tmp_path)
    bin_dir = tmp_path / "data" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "m5stack-stack-chan_2.0.0.bin").write_bytes(b"firmware")

    handler = mod.OTAHandler(
        config={
            "server": {
                "port": 8000,
                "http_port": 8003,
                "auth_key": "test-key",
                "websocket": "ws://你的IP:8000/xiaozhi/v1/",
            }
        },
    )
    req = _DummyRequest(
        headers={
            "device-id": "aa:bb:cc:dd:ee:ff",
            "client-id": "client-1",
            "device-model": "m5stack-stack-chan",
            "device-version": "1.0.0",
        }
    )
    resp = asyncio.run(handler.handle_post(req))
    payload = json.loads(resp.text)
    assert payload["firmware"]["url"] == "http://192.168.86.199:8003/xiaozhi/ota/download/m5stack-stack-chan_2.0.0.bin"
    assert payload["websocket"]["url"] == "ws://192.168.86.199:8000/xiaozhi/v1/"


def test_ota_handler_falls_back_to_get_local_ip_when_unset(monkeypatch, tmp_path):
    mod = _load_ota_module(monkeypatch, fallback_ip="10.0.0.55")
    monkeypatch.delenv("DOTTY_PUBLIC_HOST", raising=False)
    monkeypatch.chdir(tmp_path)
    bin_dir = tmp_path / "data" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "m5stack-stack-chan_2.0.0.bin").write_bytes(b"firmware")

    handler = mod.OTAHandler(
        config={
            "server": {
                "port": 8000,
                "http_port": 8003,
                "auth_key": "test-key",
                "websocket": "ws://你的IP:8000/xiaozhi/v1/",
            }
        },
    )
    req = _DummyRequest(
        headers={
            "device-id": "aa:bb:cc:dd:ee:ff",
            "client-id": "client-1",
            "device-model": "m5stack-stack-chan",
            "device-version": "1.0.0",
        }
    )
    resp = asyncio.run(handler.handle_post(req))
    payload = json.loads(resp.text)
    assert payload["firmware"]["url"] == "http://10.0.0.55:8003/xiaozhi/ota/download/m5stack-stack-chan_2.0.0.bin"
    assert payload["websocket"]["url"] == "ws://10.0.0.55:8000/xiaozhi/v1/"
