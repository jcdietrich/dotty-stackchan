"""Verify idle session timeout closes silently unless explicitly customized.

Upstream xiaozhi-esp32-server's base config.yaml sets ``end_prompt.enable: true``
with a Chinese farewell prompt ("时间过得真快..."). Any deployment whose
``.config.yaml`` omits ``end_prompt`` inherits that default, causing Dotty to
announce dismay on sign-off. Both patched copies of ``receiveAudioHandle.py``
must close silently for disabled, missing, empty, or upstream-default prompts.
"""
import asyncio
import importlib.util as _ilu
import pathlib
import sys
import time
import types
import unittest
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

_ROOT = pathlib.Path(__file__).parent.parent

_UPSTREAM_CHINESE_PROMPT = (
    '请你以"时间过得真快"未来头，用富有感情、依依不舍的话来结束这场对话吧！\n'
)


def _ns(**attrs):
    return types.SimpleNamespace(**attrs)


@contextmanager
def _stubbed(**modules):
    missing = object()
    saved = {name: sys.modules.get(name, missing) for name in modules}
    try:
        sys.modules.update(modules)
        yield
    finally:
        for name, module in saved.items():
            if module is missing:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def _load_rah(rel_path: str, mod_name: str):
    stubs = {
        "core": _ns(),
        "core.utils": _ns(),
        "core.handle": _ns(),
        "core.utils.util": _ns(audio_to_data=lambda *a, **k: None),
        "core.handle.abortHandle": _ns(handleAbortMessage=AsyncMock()),
        "core.handle.intentHandler": _ns(handle_user_intent=AsyncMock(return_value=False)),
        "core.utils.output_counter": _ns(check_device_output_limit=lambda *a: False),
        "core.handle.sendAudioHandle": _ns(send_stt_message=AsyncMock(), SentenceType=object),
        "core.utils.device_command": _ns(call_tool=AsyncMock()),
    }
    with _stubbed(**stubs):
        spec = _ilu.spec_from_file_location(mod_name, _ROOT / rel_path)
        mod = _ilu.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        return mod


_MODULES = [
    ("root", _load_rah("receiveAudioHandle.py", "rah_root_idle_close_test")),
    (
        "xiaozhi_patch",
        _load_rah(
            "custom-providers/xiaozhi-patches/receiveAudioHandle.py",
            "rah_patch_idle_close_test",
        ),
    ),
]


def _idle_conn(config):
    return _ns(
        logger=MagicMock(),
        config={"close_connection_no_voice_time": 10, **config},
        last_activity_time=(time.time() - 60) * 1000,
        close_after_chat=False,
        client_abort=True,
        close=AsyncMock(),
    )


class TestNoVoiceCloseConnect(unittest.TestCase):
    def test_closes_silently_when_end_prompt_missing(self):
        for label, mod in _MODULES:
            with self.subTest(module=label):
                conn = _idle_conn({})
                with patch.object(mod, "startToChat", new=AsyncMock()) as chat:
                    asyncio.run(mod.no_voice_close_connect(conn, have_voice=False))
                conn.close.assert_awaited_once()
                chat.assert_not_called()

    def test_closes_silently_when_end_prompt_disabled(self):
        for label, mod in _MODULES:
            with self.subTest(module=label):
                conn = _idle_conn({"end_prompt": {"enable": False, "prompt": "Bye!"}})
                with patch.object(mod, "startToChat", new=AsyncMock()) as chat:
                    asyncio.run(mod.no_voice_close_connect(conn, have_voice=False))
                conn.close.assert_awaited_once()
                chat.assert_not_called()

    def test_closes_silently_when_upstream_chinese_default_inherited(self):
        for label, mod in _MODULES:
            with self.subTest(module=label):
                conn = _idle_conn(
                    {"end_prompt": {"enable": True, "prompt": _UPSTREAM_CHINESE_PROMPT}}
                )
                with patch.object(mod, "startToChat", new=AsyncMock()) as chat:
                    asyncio.run(mod.no_voice_close_connect(conn, have_voice=False))
                conn.close.assert_awaited_once()
                chat.assert_not_called()

    def test_closes_silently_when_enabled_with_empty_prompt(self):
        for label, mod in _MODULES:
            with self.subTest(module=label):
                conn = _idle_conn({"end_prompt": {"enable": True, "prompt": "   "}})
                with patch.object(mod, "startToChat", new=AsyncMock()) as chat:
                    asyncio.run(mod.no_voice_close_connect(conn, have_voice=False))
                conn.close.assert_awaited_once()
                chat.assert_not_called()

    def test_speaks_custom_end_prompt_when_explicitly_enabled(self):
        for label, mod in _MODULES:
            with self.subTest(module=label):
                conn = _idle_conn({"end_prompt": {"enable": True, "prompt": "Catch you later."}})
                with patch.object(mod, "startToChat", new=AsyncMock()) as chat:
                    asyncio.run(mod.no_voice_close_connect(conn, have_voice=False))
                conn.close.assert_not_called()
                chat.assert_awaited_once_with(conn, "Catch you later.", injected=True)


if __name__ == "__main__":
    unittest.main()
