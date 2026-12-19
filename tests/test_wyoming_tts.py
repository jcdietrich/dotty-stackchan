"""Unit tests for custom-providers/tts/wyoming_tts.py (U1: AE1, AE2, AE3)."""

import array
import asyncio
import importlib.util
import math
import queue
import sys
import threading
import types
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WYOMING_TTS_PATH = REPO_ROOT / "custom-providers" / "tts" / "wyoming_tts.py"


def _load_wyoming_tts_module():
    config_mod = types.ModuleType("config")
    logger_mod = types.ModuleType("config.logger")
    logged = {"info": [], "warning": [], "error": []}

    class _DummyLogger:
        def bind(self, **_kw):
            return self

        def info(self, msg, *_a, **_kw):
            logged["info"].append(str(msg))

        def warning(self, msg, *_a, **_kw):
            logged["warning"].append(str(msg))

        def error(self, msg, *_a, **_kw):
            logged["error"].append(str(msg))

    logger_mod.setup_logging = lambda: _DummyLogger()
    config_mod.logger = logger_mod

    core_mod = types.ModuleType("core")
    providers_mod = types.ModuleType("core.providers")
    tts_pkg = types.ModuleType("core.providers.tts")
    base_mod = types.ModuleType("core.providers.tts.base")
    dto_pkg = types.ModuleType("core.providers.tts.dto")
    dto_mod = types.ModuleType("core.providers.tts.dto.dto")
    utils_pkg = types.ModuleType("core.utils")
    opus_mod = types.ModuleType("core.utils.opus_encoder_utils")
    text_utils_mod = types.ModuleType("core.utils.textUtils")
    tts_utils_mod = types.ModuleType("core.utils.tts")

    class _TTSProviderBase:
        def __init__(self, config, delete_audio_file):
            self.config = config
            self.delete_audio_file = delete_audio_file
            self.tts_audio_queue = queue.Queue()
            self.tts_text_queue = queue.Queue()
            self.tts_stop_request = False
            self.opus_frames = []
            self.before_stop_called = 0
            self.conn = types.SimpleNamespace(
                client_abort=False,
                stop_event=threading.Event(),
            )

        def handle_opus(self, opus_data):
            self.opus_frames.append(opus_data)

        def _process_before_stop_play_files(self):
            self.before_stop_called += 1

        async def close(self):
            pass

    class _InterfaceType:
        SINGLE_STREAM = "single_stream"

    class _SentenceType:
        FIRST = "FIRST"
        MIDDLE = "MIDDLE"
        LAST = "LAST"

    class _ContentType:
        TEXT = "TEXT"
        FILE = "FILE"

    class _DummyOpusEncoder:
        def __init__(self, sample_rate=24000, channels=1, frame_size_ms=60):
            self.sample_rate = sample_rate
            self.channels = channels
            self.frame_size_ms = frame_size_ms
            self.closed = False

        def encode_pcm_to_opus_stream(self, frame, end_of_stream=False, callback=None):
            if callback:
                callback((len(frame), end_of_stream))

        def close(self):
            self.closed = True

    class _DummyMarkdownCleaner:
        @staticmethod
        def clean_markdown(text):
            return text

    base_mod.TTSProviderBase = _TTSProviderBase
    dto_mod.ContentType = _ContentType
    dto_mod.InterfaceType = _InterfaceType
    dto_mod.SentenceType = _SentenceType
    opus_mod.OpusEncoderUtils = _DummyOpusEncoder
    text_utils_mod.get_string_no_punctuation_or_emoji = lambda s: s.strip()
    tts_utils_mod.MarkdownCleaner = _DummyMarkdownCleaner
    utils_pkg.opus_encoder_utils = opus_mod
    utils_pkg.textUtils = text_utils_mod

    saved = {}
    stubs = {
        "config": config_mod,
        "config.logger": logger_mod,
        "core": core_mod,
        "core.providers": providers_mod,
        "core.providers.tts": tts_pkg,
        "core.providers.tts.base": base_mod,
        "core.providers.tts.dto": dto_pkg,
        "core.providers.tts.dto.dto": dto_mod,
        "core.utils": utils_pkg,
        "core.utils.opus_encoder_utils": opus_mod,
        "core.utils.textUtils": text_utils_mod,
        "core.utils.tts": tts_utils_mod,
    }
    for name, mod in stubs.items():
        saved[name] = sys.modules.get(name)
        sys.modules[name] = mod

    try:
        spec = importlib.util.spec_from_file_location("wyoming_tts_test", WYOMING_TTS_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._test_logged = logged
        return mod
    finally:
        for name, prev in saved.items():
            if prev is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


def test_wyoming_tts_happy_path_resamples_22050_to_24000_opus():
    """Covers AE1: synthesize with en_US-bobby-medium streams 22050 Hz PCM -> 24 kHz 60 ms Opus."""
    mod = _load_wyoming_tts_module()
    seen_req = {}

    async def _run():
        async def handle_client(reader, writer):
            ev = await mod._read_event(reader)
            seen_req["type"], seen_req["data"], _ = ev
            await mod._send_event(
                writer, "audio-start", {"rate": 22050, "width": 2, "channels": 1}
            )
            # 0.25s of 440 Hz sine wave split across 5 chunks
            n_samples = int(22050 * 0.25)
            pcm = array.array(
                "h",
                (
                    int(round(math.sin(2.0 * math.pi * 440.0 * i / 22050.0) * 12000))
                    for i in range(n_samples)
                ),
            ).tobytes()
            step = len(pcm) // 5
            for i in range(0, len(pcm), step):
                await mod._send_event(
                    writer,
                    "audio-chunk",
                    {"rate": 22050, "width": 2, "channels": 1},
                    pcm[i : i + step],
                )
            await mod._send_event(writer, "audio-stop")
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            provider = mod.TTSProvider(
                {"host": "127.0.0.1", "port": port, "voice": "en_US-bobby-medium"},
                delete_audio_file=True,
            )
            completed = await provider._synthesize_stream("Hello there", 2880)
            assert completed is True
            assert seen_req["type"] == "synthesize"
            assert seen_req["data"] == {
                "text": "Hello there",
                "voice": {"name": "en_US-bobby-medium"},
            }
            # 0.25s @ 24kHz = 6000 samples = 12000 bytes -> 4 full 2880-byte frames + 1 tail frame
            assert len(provider.opus_frames) == 5
            assert all(size == 2880 and not eos for size, eos in provider.opus_frames[:-1])
            assert provider.opus_frames[-1][1] is True

    asyncio.run(_run())


def test_wyoming_tts_barge_in_aborts_tcp_immediately():
    """Covers AE2: client_abort=True mid-stream closes TCP socket promptly and halts frames."""
    mod = _load_wyoming_tts_module()
    chunks_sent = {"count": 0}
    server_saw_disconnect = {"closed": False}

    async def _run():
        async def handle_client(reader, writer):
            await mod._read_event(reader)
            await mod._send_event(
                writer, "audio-start", {"rate": 24000, "width": 2, "channels": 1}
            )
            chunk = b"\x00\x01" * 1440  # one 60 ms frame
            try:
                for _ in range(20):
                    await mod._send_event(
                        writer,
                        "audio-chunk",
                        {"rate": 24000, "width": 2, "channels": 1},
                        chunk,
                    )
                    chunks_sent["count"] += 1
                    await asyncio.sleep(0.05)
                await mod._send_event(writer, "audio-stop")
            except (ConnectionResetError, BrokenPipeError):
                server_saw_disconnect["closed"] = True
            finally:
                writer.close()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            provider = mod.TTSProvider(
                {"host": "127.0.0.1", "port": port, "voice": "en_US-bobby-medium"},
                delete_audio_file=True,
            )

            async def trigger_abort():
                await asyncio.sleep(0.12)
                provider.conn.client_abort = True

            abort_task = asyncio.create_task(trigger_abort())
            completed = await provider._synthesize_stream("Long sentence", 2880)
            await abort_task

            assert completed is False
            # Should have aborted well before all 20 chunks (1.0 s)
            assert len(provider.opus_frames) < 10

    asyncio.run(_run())


def test_wyoming_tts_missing_voice_error_fails_loudly_without_fallback():
    """Covers AE3: Wyoming error for missing voice logs error and never retries without voice."""
    mod = _load_wyoming_tts_module()
    requests_seen = []

    async def _run():
        async def handle_client(reader, writer):
            ev = await mod._read_event(reader)
            requests_seen.append(ev[1])
            await mod._send_event(
                writer, "error", {"text": "VoiceNotFoundError: en_US-bobby-medium"}
            )
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            provider = mod.TTSProvider(
                {"host": "127.0.0.1", "port": port, "voice": "en_US-bobby-medium"},
                delete_audio_file=True,
            )
            try:
                await provider._synthesize_stream("Hi", 2880)
                assert False, "Expected RuntimeError on Wyoming error event"
            except RuntimeError as exc:
                assert "en_US-bobby-medium" in str(exc)
            # Must not retry with a fallback/empty voice
            assert len(requests_seen) == 1
            assert requests_seen[0]["voice"] == {"name": "en_US-bobby-medium"}

    asyncio.run(_run())


def test_wyoming_tts_unreachable_server_does_not_crash_provider():
    """Covers AE3: unreachable core-piper logs actionable error and emits LAST without crashing."""
    mod = _load_wyoming_tts_module()
    provider = mod.TTSProvider(
        {"host": "127.0.0.1", "port": 1, "voice": "en_US-bobby-medium", "timeout": 1.0},
        delete_audio_file=True,
    )
    provider.text_to_speak("Hello", is_last=True)
    items = []
    while not provider.tts_audio_queue.empty():
        items.append(provider.tts_audio_queue.get_nowait())
    assert items[0][0] == "FIRST"
    assert items[-1][0] == "LAST"
    assert any("en_US-bobby-medium" in msg for msg in mod._test_logged["error"])


def test_wyoming_tts_emoji_only_skips_network_and_finishes():
    mod = _load_wyoming_tts_module()
    provider = mod.TTSProvider(
        {"host": "127.0.0.1", "port": 1, "voice": "en_US-bobby-medium"},
        delete_audio_file=True,
    )
    provider.text_to_speak("😊🎉", is_last=True)
    assert provider.tts_audio_queue.empty()
    assert provider.before_stop_called == 1


def test_streaming_resampler_preserves_phase_continuity():
    mod = _load_wyoming_tts_module()
    pcm = array.array(
        "h",
        (
            int(round(math.sin(2.0 * math.pi * 220.0 * i / 22050.0) * 16000))
            for i in range(4410)
        ),
    ).tobytes()

    # Single-shot vs multi-chunk streaming should produce nearly identical output length & smooth diff
    r_single = mod._StreamingResampler(22050, 24000)
    out_single = array.array("h")
    out_single.frombytes(r_single.process(pcm))

    r_chunk = mod._StreamingResampler(22050, 24000)
    parts = []
    step = 442  # odd-ish chunk size (221 samples)
    for i in range(0, len(pcm), step):
        parts.append(r_chunk.process(pcm[i : i + step]))
    out_chunk = array.array("h")
    out_chunk.frombytes(b"".join(parts))

    assert abs(len(out_single) - len(out_chunk)) <= 2
    n = min(len(out_single), len(out_chunk))
    # Max sample-to-sample jump in a 220 Hz sine at 24 kHz is ~920; clicks would spike >3000
    max_diff = max(abs(out_chunk[i + 1] - out_chunk[i]) for i in range(n - 1))
    assert max_diff < 1200
