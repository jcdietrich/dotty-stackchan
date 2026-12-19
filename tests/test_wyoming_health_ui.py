"""Unit tests for Wyoming ASR/TTS degraded health surface in bridge/dashboard.py (U1: AE3)."""

import asyncio
import json

import bridge.dashboard as dash


async def _start_mock_wyoming(payload: dict):
    async def handle(reader, writer):
        await reader.readline()
        data = json.dumps(payload).encode("utf-8")
        hdr = json.dumps({"type": "info", "data_length": len(data)}).encode("utf-8") + b"\n"
        writer.write(hdr + data)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port


def test_probe_wyoming_healthy_and_missing_voice():
    """Covers AE3: healthy probe passes; missing en_US-bobby-medium surfaces actionable detail."""

    async def _run():
        dash._wyoming_probe_cache.clear()
        asr_srv, asr_port = await _start_mock_wyoming({"asr": [{"name": "faster-whisper"}]})
        tts_ok_srv, tts_ok_port = await _start_mock_wyoming(
            {"tts": [{"name": "piper", "voices": [{"name": "en_US-bobby-medium"}]}]}
        )
        tts_miss_srv, tts_miss_port = await _start_mock_wyoming(
            {"tts": [{"name": "piper", "voices": [{"name": "en_US-lessac-medium"}]}]}
        )
        async with asr_srv, tts_ok_srv, tts_miss_srv:
            r_asr = await dash._probe_wyoming_service("127.0.0.1", asr_port, "asr")
            assert r_asr["configured"] is True and r_asr["ok"] is True

            r_tts_ok = await dash._probe_wyoming_service(
                "127.0.0.1", tts_ok_port, "tts", "en_US-bobby-medium"
            )
            assert r_tts_ok["configured"] is True and r_tts_ok["ok"] is True
            assert "en_US-bobby-medium" in r_tts_ok["detail"]

            r_tts_miss = await dash._probe_wyoming_service(
                "127.0.0.1", tts_miss_port, "tts", "en_US-bobby-medium"
            )
            assert r_tts_miss["configured"] is True and r_tts_miss["ok"] is False
            assert "en_US-bobby-medium" in r_tts_miss["detail"]
            assert "/share/piper/" in r_tts_miss["detail"]

            r_down = await dash._probe_wyoming_service(
                "127.0.0.1", 1, "tts", "en_US-bobby-medium", timeout=0.3
            )
            assert r_down["configured"] is True and r_down["ok"] is False
            assert "core_piper" in r_down["detail"]

    asyncio.run(_run())
