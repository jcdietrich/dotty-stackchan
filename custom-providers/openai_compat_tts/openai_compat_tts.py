"""OpenAI-compatible TTS provider for xiaozhi-esp32-server.

Calls sweetheart-core's openedai-speech endpoint (or any OpenAI-compatible
TTS API) instead of running TTS locally. Supports voice style modulation
via the openedai-speech server's style modifiers.

Config (.config.yaml):
  OpenaiCompatTTS:
    type: openai_compat_tts
    url: http://host.docker.internal:8002/v1
    voice: southern-female
    model: tts-1-hd
"""

import json
import os
import queue
import traceback
import re

import requests

from config.logger import setup_logging
from core.providers.tts.base import TTSProviderBase
from core.providers.tts.dto.dto import ContentType, InterfaceType, SentenceType
from core.utils import opus_encoder_utils, textUtils
from core.utils.tts import MarkdownCleaner

TAG = __name__
logger = setup_logging()


class TTSProvider(TTSProviderBase):
    def __init__(self, config, delete_audio_file):
        super().__init__(config, delete_audio_file)
        self.interface_type = InterfaceType.SINGLE_STREAM
        self.base_url = config.get("url", "http://host.docker.internal:8002/v1").rstrip("/")
        self.voice = config.get("voice", "southern-female")
        self.model = config.get("model", "tts-1-hd")
        self.response_format = config.get("response_format", "pcm")
        self.audio_format = "pcm"
        self.before_stop_play_files = []

        self.opus_encoder = opus_encoder_utils.OpusEncoderUtils(
            sample_rate=24000, channels=1, frame_size_ms=60
        )
        self.pcm_buffer = bytearray()

        logger.bind(tag=TAG).info(
            f"OpenAI-compat TTS: url={self.base_url} voice={self.voice} model={self.model}"
        )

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
                    f"OpenAI-compat TTS text thread error: {e}\n{traceback.format_exc()}"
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
            self._text_to_speak(text, is_last)
        except Exception as e:
            logger.bind(tag=TAG).error(
                f"OpenAI-compat TTS failed for {text!r}: {e}"
            )
        return None

    def _text_to_speak(self, text, is_last):
        text = re.sub(r"[^\x00-\x7F\u00A0-\u024F\u1E00-\u1EFF]", "", text).strip()
        if not text:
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

            url = f"{self.base_url}/audio/speech"
            payload = {
                "model": self.model,
                "input": text,
                "voice": self.voice,
                "response_format": self.response_format,
            }

            resp = requests.post(url, json=payload, timeout=30)
            if resp.status_code != 200:
                logger.bind(tag=TAG).error(
                    f"TTS API error: {resp.status_code} {resp.text[:500]}"
                )
                if is_last:
                    self._process_before_stop_play_files()
                return

            raw_pcm = resp.content
            if not raw_pcm:
                logger.bind(tag=TAG).warning(
                    f"TTS API returned no audio for {text!r}"
                )
                if is_last:
                    self._process_before_stop_play_files()
                return

            self.pcm_buffer.extend(raw_pcm)

            while len(self.pcm_buffer) >= frame_bytes:
                frame = bytes(self.pcm_buffer[:frame_bytes])
                del self.pcm_buffer[:frame_bytes]
                self.opus_encoder.encode_pcm_to_opus_stream(
                    frame, end_of_stream=False, callback=self.handle_opus
                )

            if self.pcm_buffer:
                self.opus_encoder.encode_pcm_to_opus_stream(
                    bytes(self.pcm_buffer),
                    end_of_stream=True,
                    callback=self.handle_opus,
                )
                self.pcm_buffer.clear()

            if is_last:
                self._process_before_stop_play_files()

        except Exception as e:
            logger.bind(tag=TAG).error(
                f"OpenAI-compat TTS exception for {text!r}: {e}"
            )
            self.tts_audio_queue.put((SentenceType.LAST, [], None))

    async def close(self):
        await super().close()
        if hasattr(self, "opus_encoder"):
            self.opus_encoder.close()
