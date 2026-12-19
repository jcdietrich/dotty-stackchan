import array
import asyncio
import json
import math
import os
import queue
import re
import time
import traceback
from typing import Optional, Tuple

from config.logger import setup_logging
from core.providers.tts.base import TTSProviderBase
from core.providers.tts.dto.dto import ContentType, InterfaceType, SentenceType
from core.utils import opus_encoder_utils, textUtils
from core.utils.tts import MarkdownCleaner

TAG = __name__
logger = setup_logging()

DEFAULT_HOST = "core-piper"
DEFAULT_PORT = 10200
DEFAULT_VOICE = "en_US-bobby-medium"
DEFAULT_TIMEOUT = 30.0
POLL_INTERVAL_S = 0.15
TARGET_SAMPLE_RATE = 24000
OPUS_FRAME_MS = 60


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


class _StreamingResampler:
    """Stateful linear resampler that carries 1-sample boundary + fractional phase
    across chunks so streaming 22050 Hz -> 24000 Hz produces zero chunk-boundary clicks."""

    def __init__(self, src_rate: int, dst_rate: int = TARGET_SAMPLE_RATE):
        self.src_rate = max(1, int(src_rate))
        self.dst_rate = max(1, int(dst_rate))
        self._step = self.src_rate / float(self.dst_rate)
        self._prev_sample: Optional[float] = None
        self._phase: float = 0.0

    def process(self, pcm_bytes: bytes) -> bytes:
        if not pcm_bytes:
            return b""
        if self.src_rate == self.dst_rate:
            return pcm_bytes

        samples = array.array("h")
        samples.frombytes(pcm_bytes[: len(pcm_bytes) & ~1])
        if not samples:
            return b""

        if self._prev_sample is not None:
            buf = [self._prev_sample]
            buf.extend(samples)
            start = self._phase
        else:
            buf = list(samples)
            start = 0.0

        max_pos = float(len(buf) - 1)
        if max_pos <= 0.0 or start > max_pos:
            self._prev_sample = float(buf[-1])
            self._phase = max(0.0, start - max_pos)
            return b""

        step = self._step
        n_out = int(math.floor((max_pos - start) / step)) + 1
        if n_out <= 0:
            self._prev_sample = float(buf[-1])
            return b""

        out = array.array("h")
        pos = start
        last_idx = len(buf) - 1
        for _ in range(n_out):
            idx = int(pos)
            frac = pos - idx
            if idx >= last_idx:
                val = buf[last_idx]
            else:
                val = buf[idx] + frac * (buf[idx + 1] - buf[idx])
            iv = int(round(val))
            if iv < -32768:
                iv = -32768
            elif iv > 32767:
                iv = 32767
            out.append(iv)
            pos += step

        self._phase = (start + n_out * step) - max_pos
        self._prev_sample = float(buf[-1])
        return out.tobytes()


class TTSProvider(TTSProviderBase):
    """Remote Wyoming TCP TTS provider (e.g. Home Assistant `core_piper`).

    Uses zero local TTS model RAM in xiaozhi-esp32-server by streaming
    synthesized PCM from an existing Wyoming Piper server (`core-piper:10200`
    on HAOS) and encoding 60 ms 24 kHz Opus frames to StackChan.

    Honors mid-speech barge-in by polling abort flags on a short interval
    while reading Wyoming chunks and closing the TCP socket immediately.
    Never silently substitutes another voice if the configured voice is missing.
    """

    def __init__(self, config: dict, delete_audio_file: bool):
        super().__init__(config, delete_audio_file)
        self.interface_type = InterfaceType.SINGLE_STREAM
        self.audio_format = "pcm"
        self.before_stop_play_files = []

        self.host = str(config.get("host") or DEFAULT_HOST).strip()
        self.port = int(config.get("port") or DEFAULT_PORT)
        self.voice = str(
            config.get("private_voice") or config.get("voice") or DEFAULT_VOICE
        ).strip()
        self.timeout = float(config.get("timeout") or DEFAULT_TIMEOUT)
        self.output_dir = config.get("output_dir")
        if self.output_dir:
            os.makedirs(self.output_dir, exist_ok=True)

        self.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
            sample_rate=TARGET_SAMPLE_RATE,
            channels=1,
            frame_size_ms=OPUS_FRAME_MS,
        )
        self.pcm_buffer = bytearray()

        logger.bind(tag=TAG).info(
            f"Initialized Wyoming TTS provider: {self.host}:{self.port} "
            f"voice={self.voice!r} timeout={self.timeout}s"
        )

    def _should_abort(self) -> bool:
        if getattr(self, "tts_stop_request", False):
            return True
        conn = getattr(self, "conn", None)
        if conn is None:
            return False
        if getattr(conn, "client_abort", False):
            return True
        stop_event = getattr(conn, "stop_event", None)
        if stop_event is not None and stop_event.is_set():
            return True
        return False

    def tts_text_priority_thread(self):
        while not self.conn.stop_event.is_set():
            try:
                message = self.tts_text_queue.get(timeout=1)
                if message.sentence_type == SentenceType.FIRST:
                    self.tts_stop_request = False
                    self.processed_chars = 0
                    self.tts_text_buff = []
                    self.before_stop_play_files.clear()
                elif ContentType.TEXT == message.content_type:
                    self.tts_text_buff.append(message.content_detail)
                    segment_text = self._get_segment_text()
                    if segment_text:
                        self.to_tts_single_stream(segment_text)
                elif ContentType.FILE == message.content_type:
                    if message.content_file and os.path.exists(message.content_file):
                        self._process_audio_file_stream(
                            message.content_file,
                            callback=lambda audio_data: self.handle_audio_file(
                                audio_data, message.content_detail
                            ),
                        )

                if message.sentence_type == SentenceType.LAST:
                    self._process_remaining_text_stream(True)
            except queue.Empty:
                continue
            except Exception as e:
                logger.bind(tag=TAG).error(
                    f"Wyoming TTS text thread error: {e}\n{traceback.format_exc()}"
                )

    def _process_remaining_text_stream(self, is_last=False):
        full_text = "".join(self.tts_text_buff)
        remaining_text = full_text[self.processed_chars :]
        if remaining_text:
            segment_text = textUtils.get_string_no_punctuation_or_emoji(remaining_text)
            if segment_text:
                self.to_tts_single_stream(segment_text, is_last)
                self.processed_chars += len(full_text)
            else:
                self._process_before_stop_play_files()
        else:
            self._process_before_stop_play_files()

    def to_tts_single_stream(self, text, is_last=False):
        text = MarkdownCleaner.clean_markdown(text)
        try:
            self.text_to_speak(text, is_last)
        except Exception as e:
            logger.bind(tag=TAG).error(f"Wyoming TTS synth failed for {text!r}: {e}")
        return None

    async def _synthesize_stream(self, text: str, frame_bytes: int) -> bool:
        """Stream synthesized PCM from Wyoming Piper and push 60 ms Opus frames.
        Returns True if completed normally, False if aborted mid-stream."""
        if self._should_abort():
            return False

        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port),
            timeout=min(self.timeout, 10.0),
        )
        t_start = time.monotonic()
        t_first_audio: Optional[float] = None
        try:
            synth_data: dict = {"text": text}
            if self.voice:
                synth_data["voice"] = {"name": self.voice}
            await _send_event(writer, "synthesize", synth_data)

            resampler: Optional[_StreamingResampler] = None
            src_rate = TARGET_SAMPLE_RATE
            deadline = time.monotonic() + self.timeout
            got_audio = False

            while True:
                if self._should_abort():
                    return False

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise asyncio.TimeoutError(
                        f"Wyoming TTS timed out after {self.timeout}s ({self.host}:{self.port})"
                    )

                try:
                    ev = await asyncio.wait_for(
                        _read_event(reader),
                        timeout=min(POLL_INTERVAL_S, remaining),
                    )
                except asyncio.TimeoutError:
                    # Poll abort flags even if core_piper is paused mid-sentence
                    continue

                if ev is None:
                    if not got_audio:
                        raise EOFError(
                            f"Wyoming TTS server {self.host}:{self.port} closed before audio "
                            f"(verify voice {self.voice!r} is present in /share/piper/)"
                        )
                    break

                ev_type, ev_data, payload = ev
                if ev_type == "audio-start":
                    src_rate = int(ev_data.get("rate") or TARGET_SAMPLE_RATE)
                    resampler = _StreamingResampler(src_rate, TARGET_SAMPLE_RATE)
                elif ev_type == "audio-chunk":
                    if self._should_abort():
                        return False
                    if not payload:
                        continue
                    got_audio = True
                    if t_first_audio is None:
                        t_first_audio = time.monotonic() - t_start
                    if resampler is None:
                        chunk_rate = int(ev_data.get("rate") or src_rate)
                        resampler = _StreamingResampler(chunk_rate, TARGET_SAMPLE_RATE)
                    pcm_24k = resampler.process(payload)
                    if pcm_24k:
                        self.pcm_buffer.extend(pcm_24k)
                        while len(self.pcm_buffer) >= frame_bytes:
                            if self._should_abort():
                                return False
                            frame = bytes(self.pcm_buffer[:frame_bytes])
                            del self.pcm_buffer[:frame_bytes]
                            self.opus_encoder.encode_pcm_to_opus_stream(
                                frame, end_of_stream=False, callback=self.handle_opus
                            )
                elif ev_type == "audio-stop":
                    break
                elif ev_type == "error":
                    err_text = str(ev_data.get("text") or ev_data)
                    raise RuntimeError(
                        f"Wyoming TTS error for voice {self.voice!r} "
                        f"({self.host}:{self.port}): {err_text}"
                    )

            if self._should_abort():
                return False

            if self.pcm_buffer:
                self.opus_encoder.encode_pcm_to_opus_stream(
                    bytes(self.pcm_buffer),
                    end_of_stream=True,
                    callback=self.handle_opus,
                )
                self.pcm_buffer.clear()

            if t_first_audio is not None:
                logger.bind(tag=TAG).info(
                    f"Wyoming TTS ok voice={self.voice!r} ttfa={t_first_audio:.3f}s "
                    f"total={time.monotonic() - t_start:.3f}s"
                )
            else:
                logger.bind(tag=TAG).warning(
                    f"Wyoming TTS returned no audio for {text!r} (voice={self.voice!r})"
                )
            return True
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    def text_to_speak(self, text: str, is_last: bool):
        # Strip emojis and non-speakable Unicode (matching piper_local.py)
        text = re.sub(r"[^\x00-\x7F\u00A0-\u024F\u1E00-\u1EFF]", "", text).strip()
        if not text:
            if is_last:
                self._process_before_stop_play_files()
            return
        if self._should_abort():
            return

        frame_bytes = int(
            self.opus_encoder.sample_rate
            * self.opus_encoder.channels
            * self.opus_encoder.frame_size_ms
            / 1000
            * 2
        )

        try:
            self.pcm_buffer.clear()
            self.tts_audio_queue.put((SentenceType.FIRST, [], text))

            completed = asyncio.run(self._synthesize_stream(text, frame_bytes))
            if not completed:
                self.pcm_buffer.clear()
                logger.bind(tag=TAG).info(
                    f"Wyoming TTS aborted mid-stream for {text!r}"
                )
                return

            if is_last:
                self._process_before_stop_play_files()

        except Exception as e:
            self.pcm_buffer.clear()
            logger.bind(tag=TAG).error(
                f"Wyoming TTS exception for {text!r} ({self.host}:{self.port}, "
                f"voice={self.voice!r}): {e}"
            )
            self.tts_audio_queue.put((SentenceType.LAST, [], None))

    async def close(self):
        await super().close()
        if hasattr(self, "opus_encoder"):
            self.opus_encoder.close()
