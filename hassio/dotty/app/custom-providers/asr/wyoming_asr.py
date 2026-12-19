import asyncio
import json
import os
import time
from typing import List, Optional, Tuple

from config.logger import setup_logging
from core.providers.asr.base import ASRProviderBase
from core.providers.asr.dto.dto import InterfaceType

TAG = __name__
logger = setup_logging()

MAX_RETRIES = 2
RETRY_DELAY = 0.5  # seconds
DEFAULT_HOST = "core-whisper"
DEFAULT_PORT = 10300
DEFAULT_TIMEOUT = 30.0
CHUNK_BYTES = 32000  # 1.0 s of 16 kHz 16-bit mono PCM per Wyoming audio-chunk


async def _send_event(
    writer: asyncio.StreamWriter,
    event_type: str,
    data: Optional[dict] = None,
    payload: bytes = b"",
) -> None:
    """Serialize and write one Wyoming JSONL(+data+payload) event."""
    header: dict = {"type": event_type}
    data_bytes = (
        json.dumps(data, separators=(",", ":")).encode("utf-8") if data else b""
    )
    if data_bytes:
        header["data_length"] = len(data_bytes)
    if payload:
        header["payload_length"] = len(payload)
    line = (json.dumps(header, separators=(",", ":")) + "\n").encode("utf-8")
    writer.write(line)
    if data_bytes:
        writer.write(data_bytes)
    if payload:
        writer.write(payload)
    await writer.drain()


async def _read_event(
    reader: asyncio.StreamReader,
) -> Optional[Tuple[str, dict, bytes]]:
    """Read one Wyoming event. Returns None on clean EOF."""
    line = await reader.readline()
    if not line:
        return None
    header = json.loads(line.decode("utf-8"))
    event_type = str(header.get("type") or "")
    data = dict(header.get("data") or {})
    data_length = int(header.get("data_length") or 0)
    if data_length > 0:
        raw_data = await reader.readexactly(data_length)
        data.update(json.loads(raw_data.decode("utf-8")))
    payload_length = int(header.get("payload_length") or 0)
    payload = await reader.readexactly(payload_length) if payload_length > 0 else b""
    return event_type, data, payload


class ASRProvider(ASRProviderBase):
    """Remote Wyoming TCP ASR provider (e.g. Home Assistant `core_whisper`).

    Uses zero local ASR model RAM in xiaozhi-esp32-server by streaming
    SileroVAD-segmented 16 kHz 16-bit mono PCM to an existing Wyoming
    speech-to-text server (`core-whisper:10300` on HAOS).

    Mirrors whisper_local.py / sensevoice_onnx.py's contract:
    speech_to_text returns ({"content": "<utt>"}, file_path).
    """

    def __init__(self, config: dict, delete_audio_file: bool):
        super().__init__()

        self.interface_type = InterfaceType.LOCAL
        self.host = str(config.get("host") or DEFAULT_HOST).strip()
        self.port = int(config.get("port") or DEFAULT_PORT)
        self.language = str(config.get("language") or "en").strip()
        self.model_name = str(config.get("model_name") or "").strip()
        self.timeout = float(config.get("timeout") or DEFAULT_TIMEOUT)
        self.output_dir = config.get("output_dir")
        self.delete_audio_file = delete_audio_file

        if self.output_dir:
            os.makedirs(self.output_dir, exist_ok=True)

        logger.bind(tag=TAG).info(
            f"Initialized Wyoming ASR provider: {self.host}:{self.port} "
            f"language={self.language} timeout={self.timeout}s"
        )

    async def _transcribe_once(self, pcm_bytes: bytes) -> str:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=min(self.timeout, 10.0),
        )
        try:
            transcribe_data: dict = {}
            if self.language and self.language.lower() != "auto":
                transcribe_data["language"] = self.language
            if self.model_name:
                transcribe_data["name"] = self.model_name
            await _send_event(writer, "transcribe", transcribe_data or None)

            audio_fmt = {"rate": 16000, "width": 2, "channels": 1}
            await _send_event(writer, "audio-start", audio_fmt)

            for offset in range(0, len(pcm_bytes), CHUNK_BYTES):
                chunk = pcm_bytes[offset : offset + CHUNK_BYTES]
                await _send_event(writer, "audio-chunk", audio_fmt, chunk)

            await _send_event(writer, "audio-stop")

            chunks: List[str] = []
            while True:
                ev = await asyncio.wait_for(_read_event(reader), timeout=self.timeout)
                if ev is None:
                    raise EOFError(
                        f"Wyoming server {self.host}:{self.port} closed before transcript"
                    )
                ev_type, ev_data, _ = ev
                if ev_type == "transcript":
                    return str(ev_data.get("text") or "").strip()
                if ev_type == "transcript-chunk":
                    part = str(ev_data.get("text") or "")
                    if part:
                        chunks.append(part)
                elif ev_type == "transcript-stop":
                    return "".join(chunks).strip()
                elif ev_type == "error":
                    raise RuntimeError(
                        f"Wyoming ASR error: {ev_data.get('text') or ev_data}"
                    )
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def speech_to_text(
        self, opus_data: List[bytes], session_id: str, audio_format="opus", artifacts=None
    ) -> Tuple[Optional[dict], Optional[str]]:
        if artifacts is None or not getattr(artifacts, "pcm_bytes", None):
            return "", None

        pcm_bytes = artifacts.pcm_bytes
        retry_count = 0
        while retry_count < MAX_RETRIES:
            try:
                start_time = time.time()
                content = await self._transcribe_once(pcm_bytes)
                text = {"content": content}

                dt = time.time() - start_time
                logger.bind(tag=TAG).info(f"语音识别耗时: {dt:.3f}s | 结果: {content}")

                try:
                    dur = len(pcm_bytes) / (16000.0 * 2.0)
                    rtf = dt / dur if dur > 0 else 0.0
                    logger.bind(tag=TAG).info(
                        f"ASR-RTF provider=wyoming_asr host={self.host}:{self.port} "
                        f"dur={dur:.2f}s proc={dt:.3f}s rtf={rtf:.3f} | {content!r}"
                    )
                except Exception as _e:
                    logger.bind(tag=TAG).warning(
                        f"ASR-RTF log failed (non-fatal): {_e}"
                    )

                return text, artifacts.file_path

            except (OSError, EOFError, asyncio.TimeoutError) as e:
                retry_count += 1
                if retry_count >= MAX_RETRIES:
                    logger.bind(tag=TAG).error(
                        f"Wyoming ASR failed after {retry_count} attempts "
                        f"({self.host}:{self.port}): {e}",
                        exc_info=True,
                    )
                    return "", None
                logger.bind(tag=TAG).warning(
                    f"Wyoming ASR error ({self.host}:{self.port}), retrying "
                    f"({retry_count}/{MAX_RETRIES}): {e}"
                )
                await asyncio.sleep(RETRY_DELAY)

            except Exception as e:
                logger.bind(tag=TAG).error(f"Wyoming ASR failed: {e}", exc_info=True)
                return "", None

        return "", None
