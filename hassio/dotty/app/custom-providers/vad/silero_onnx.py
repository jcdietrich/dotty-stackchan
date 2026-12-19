import os
import time

import numpy as np
import onnxruntime
import opuslib_next

from config.logger import setup_logging
from core.providers.vad.base import VADProviderBase

TAG = __name__
logger = setup_logging()


def _resolve_model_path(config: dict) -> str:
    explicit = str(config.get("model_path") or "").strip()
    if explicit:
        return explicit
    model_dir = str(config.get("model_dir") or "models/silero-vad").strip()
    candidates = [
        os.path.join(model_dir, "silero_vad.onnx"),
        os.path.join(model_dir, "src", "silero_vad", "data", "silero_vad.onnx"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


class VADProvider(VADProviderBase):
    """Lightweight ONNX Runtime SileroVAD v5 provider (no PyTorch).

    Drop-in replacement for upstream PyTorch SileroVAD in xiaozhi-esp32-server
    v0.9.3, eliminating ~2.5 GB of torch/torchaudio from the HAOS base image.
    """

    def __init__(self, config: dict):
        logger.bind(tag=TAG).info("SileroOnnxVAD", config)

        model_path = _resolve_model_path(config)
        if not os.path.isfile(model_path):
            raise FileNotFoundError(
                f"SileroVAD ONNX model not found: {model_path!r} "
                "(expected silero_vad.onnx baked into the slim base image)"
            )

        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self.session = onnxruntime.InferenceSession(
            model_path, providers=["CPUExecutionProvider"], sess_options=opts
        )

        threshold = config.get("threshold", 0.5)
        threshold_low = config.get("threshold_low", 0.2)
        min_silence_duration_ms = config.get("min_silence_duration_ms", 600)

        self.vad_threshold = float(threshold) if threshold not in (None, "") else 0.5
        self.vad_threshold_low = (
            float(threshold_low) if threshold_low not in (None, "") else 0.2
        )
        self.silence_threshold_ms = (
            int(min_silence_duration_ms)
            if min_silence_duration_ms not in (None, "")
            else 600
        )
        self.frame_window_threshold = int(config.get("frame_window_threshold", 3))

    def _init_connection_state(self, conn) -> None:
        if not hasattr(conn, "_vad_opus_decoder") or conn._vad_opus_decoder is None:
            conn._vad_opus_decoder = opuslib_next.Decoder(16000, 1)
        if not hasattr(conn, "_vad_state") or conn._vad_state is None:
            conn._vad_state = np.zeros((2, 1, 128), dtype=np.float32)
        if not hasattr(conn, "_vad_context") or conn._vad_context is None:
            conn._vad_context = np.zeros((1, 64), dtype=np.float32)

    def reset_connection_state(self, conn) -> None:
        """Reset per-connection LSTM state and context between utterances."""
        conn._vad_state = np.zeros((2, 1, 128), dtype=np.float32)
        conn._vad_context = np.zeros((1, 64), dtype=np.float32)
        conn.last_is_voice = False

    def release_conn_resources(self, conn) -> None:
        for attr in ("_vad_opus_decoder", "_vad_state", "_vad_context"):
            if hasattr(conn, attr):
                try:
                    delattr(conn, attr)
                except Exception:
                    pass

    def is_vad(self, conn, opus_packet: bytes) -> bool:
        if getattr(conn, "client_listen_mode", None) == "manual":
            return True

        try:
            self._init_connection_state(conn)
            pcm_frame = conn._vad_opus_decoder.decode(opus_packet, 960)
            conn.client_audio_buffer.extend(pcm_frame)

            client_have_voice = False
            while len(conn.client_audio_buffer) >= 512 * 2:
                chunk = bytes(conn.client_audio_buffer[: 512 * 2])
                conn.client_audio_buffer = conn.client_audio_buffer[512 * 2 :]

                audio_int16 = np.frombuffer(chunk, dtype=np.int16)
                audio_float32 = audio_int16.astype(np.float32) / 32768.0
                audio_input = np.concatenate(
                    [conn._vad_context, audio_float32.reshape(1, -1)], axis=1
                ).astype(np.float32)

                ort_inputs = {
                    "input": audio_input,
                    "state": conn._vad_state,
                    "sr": np.array(16000, dtype=np.int64),
                }
                out, state = self.session.run(None, ort_inputs)

                conn._vad_state = state
                conn._vad_context = audio_input[:, -64:]
                speech_prob = float(out.item()) if hasattr(out, "item") else float(out)

                if speech_prob >= self.vad_threshold:
                    is_voice = True
                elif speech_prob <= self.vad_threshold_low:
                    is_voice = False
                else:
                    is_voice = bool(getattr(conn, "last_is_voice", False))

                conn.last_is_voice = is_voice
                conn.client_voice_window.append(is_voice)
                client_have_voice = (
                    conn.client_voice_window.count(True) >= self.frame_window_threshold
                )

                if conn.client_have_voice and not client_have_voice:
                    stop_duration = time.time() * 1000.0 - conn.vad_last_voice_time
                    if stop_duration >= self.silence_threshold_ms:
                        conn.client_voice_stop = True
                        self.reset_connection_state(conn)
                if client_have_voice:
                    conn.client_have_voice = True
                    conn.vad_last_voice_time = time.time() * 1000.0

            return client_have_voice
        except opuslib_next.OpusError as e:
            logger.bind(tag=TAG).info(f"SileroOnnxVAD Opus decode error: {e}")
            return False
        except Exception as e:
            logger.bind(tag=TAG).error(f"SileroOnnxVAD error processing audio: {e}")
            return False
