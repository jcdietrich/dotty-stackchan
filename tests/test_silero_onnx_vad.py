"""Unit tests for custom-providers/vad/silero_onnx.py (U3: R5, R6)."""

from collections import deque
import importlib.util
import sys
import time
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SILERO_ONNX_PATH = REPO_ROOT / "custom-providers" / "vad" / "silero_onnx.py"


class _FakeArray:
    """Minimal numpy-array stub so tests run without numpy/onnxruntime installed."""

    def __init__(self, data, shape=None):
        self._data = list(data)
        self.shape = shape or (len(self._data),)

    def astype(self, _dtype):
        return self

    def __truediv__(self, denom):
        return _FakeArray([x / denom for x in self._data], self.shape)

    def reshape(self, *shape):
        return _FakeArray(self._data, shape)

    def __getitem__(self, item):
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], slice):
            return _FakeArray(self._data[item[1]])
        return self._data[item]

    def item(self):
        return float(self._data[0])


def _load_silero_onnx(prob_sequence):
    probs = list(prob_sequence)
    calls = {"run": 0}

    fake_np = types.ModuleType("numpy")
    fake_np.float32 = "float32"
    fake_np.int16 = "int16"
    fake_np.int64 = "int64"
    fake_np.zeros = lambda shape, dtype=None: _FakeArray([0.0] * 64, shape)
    fake_np.frombuffer = lambda buf, dtype=None: _FakeArray([0] * (len(buf) // 2))
    fake_np.concatenate = lambda arrays, axis=1: _FakeArray(
        arrays[0]._data + arrays[1]._data
    )
    fake_np.array = lambda val, dtype=None: _FakeArray([val])

    class _FakeSessionOptions:
        inter_op_num_threads = 0
        intra_op_num_threads = 0

    class _FakeSession:
        def __init__(self, path, providers=None, sess_options=None):
            self.path = path
            self.providers = providers

        def run(self, _outputs, inputs):
            calls["run"] += 1
            p = probs.pop(0) if probs else 0.0
            next_state = _FakeArray([float(calls["run"])], (2, 1, 128))
            return _FakeArray([p]), next_state

    fake_ort = types.ModuleType("onnxruntime")
    fake_ort.SessionOptions = _FakeSessionOptions
    fake_ort.InferenceSession = _FakeSession

    class _FakeOpusError(Exception):
        pass

    class _FakeOpusDecoder:
        def __init__(self, sample_rate, channels):
            self.sample_rate = sample_rate
            self.channels = channels
            calls["decoder_init"] = calls.get("decoder_init", 0) + 1

        def decode(self, packet, frame_size):
            calls["decode"] = calls.get("decode", 0) + 1
            if packet == b"BAD_OPUS":
                raise _FakeOpusError("corrupt packet")
            # Return frame_size int16 samples (2 bytes each)
            return b"\x00\x00" * frame_size

    fake_opus = types.ModuleType("opuslib_next")
    fake_opus.Decoder = _FakeOpusDecoder
    fake_opus.OpusError = _FakeOpusError

    config_mod = types.ModuleType("config")
    logger_mod = types.ModuleType("config.logger")

    class _DummyLogger:
        def bind(self, **_kw):
            return self

        def info(self, *_a, **_kw):
            pass

        def error(self, *_a, **_kw):
            pass

    logger_mod.setup_logging = lambda: _DummyLogger()
    config_mod.logger = logger_mod

    core_mod = types.ModuleType("core")
    providers_mod = types.ModuleType("core.providers")
    vad_pkg = types.ModuleType("core.providers.vad")
    base_mod = types.ModuleType("core.providers.vad.base")

    class _VADProviderBase:
        pass

    base_mod.VADProviderBase = _VADProviderBase

    saved = {}
    stubs = {
        "numpy": fake_np,
        "onnxruntime": fake_ort,
        "opuslib_next": fake_opus,
        "config": config_mod,
        "config.logger": logger_mod,
        "core": core_mod,
        "core.providers": providers_mod,
        "core.providers.vad": vad_pkg,
        "core.providers.vad.base": base_mod,
    }
    for name, mod in stubs.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    try:
        spec = importlib.util.spec_from_file_location("silero_onnx_test", SILERO_ONNX_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._test_calls = calls
        return mod
    finally:
        for name, prev in saved.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


def _make_conn():
    return types.SimpleNamespace(
        client_listen_mode="auto",
        client_audio_buffer=bytearray(),
        client_voice_window=deque(maxlen=5),
        client_have_voice=False,
        client_voice_stop=False,
        last_is_voice=False,
        vad_last_voice_time=0.0,
    )


def test_silero_onnx_missing_model_raises_file_not_found(tmp_path):
    mod = _load_silero_onnx([])
    with pytest.raises(FileNotFoundError, match="silero_vad.onnx"):
        mod.VADProvider({"model_dir": str(tmp_path)})


def test_silero_onnx_speech_to_silence_triggers_stop_and_resets_state(tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"fake-onnx")
    # 3 speech frames -> triggers voice; then 3 silence frames -> triggers voice_stop + reset
    mod = _load_silero_onnx([0.9, 0.9, 0.9, 0.05, 0.05, 0.05])
    vad = mod.VADProvider(
        {"model_dir": str(tmp_path), "threshold": 0.5, "min_silence_duration_ms": 0}
    )
    conn = _make_conn()

    # Speech onset: 2 Opus packets (960 samples each = 1920 samples = 3x 512-sample VAD chunks)
    assert vad.is_vad(conn, b"opus-pkt-1") is False
    assert vad.is_vad(conn, b"opus-pkt-2") is True
    assert mod._test_calls["decode"] == 2
    assert conn.client_have_voice is True
    assert conn.client_voice_stop is False
    assert conn._vad_state._data[0] > 0.0  # state evolved

    # Silence: pkt-3 appends 2 False chunks (window still has 3 True); pkt-4 flips to False + stop
    vad.is_vad(conn, b"opus-pkt-3")
    conn.vad_last_voice_time = time.time() * 1000.0 - 500.0
    assert vad.is_vad(conn, b"opus-pkt-4") is False
    assert conn.client_voice_stop is True
    # Multi-turn reset cleared LSTM state back to zeros
    assert conn._vad_state._data[0] == 0.0


def test_silero_onnx_handles_opus_decode_error_gracefully(tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"fake-onnx")
    mod = _load_silero_onnx([0.9])
    vad = mod.VADProvider({"model_dir": str(tmp_path)})
    conn = _make_conn()
    assert vad.is_vad(conn, b"BAD_OPUS") is False
    assert mod._test_calls["run"] == 0


def test_silero_onnx_manual_mode_bypasses_inference(tmp_path):
    model = tmp_path / "silero_vad.onnx"
    model.write_bytes(b"fake-onnx")
    mod = _load_silero_onnx([0.0])
    vad = mod.VADProvider({"model_dir": str(tmp_path)})
    conn = _make_conn()
    conn.client_listen_mode = "manual"
    assert vad.is_vad(conn, b"\x00\x00" * 512) is True
    assert mod._test_calls["run"] == 0
