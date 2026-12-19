"""Generic OpenAI-compatible LLM provider for xiaozhi-esp32-server.

Works with any backend that exposes /v1/chat/completions:
  OpenAI, OpenRouter, Ollama, LM Studio, vLLM, etc.

Config lives in .config.yaml under LLM.OpenAICompat — see the repo's
.config.yaml for the full schema.
"""

import json
import os
import re
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import requests

from config.logger import setup_logging
from core.providers.llm.base import LLMProviderBase
from core.utils.textUtils import (
    FALLBACK_EMOJI,
    _SENTENCE_BOUNDARY,
    build_turn_suffix,
    enforce_face_stream,
    filter_tts_stream,
)

TAG = __name__
logger = setup_logging()

def _read_kid_mode() -> bool:
    """Read the live kid-mode toggle, falling back to startup config.

    Same contract as PiVoiceLLM's reader: the dashboard writes the shared
    state file on every toggle, so reading it per turn keeps this fallback
    provider in step with the live switch. An unreadable or unrecognised
    file falls back to DOTTY_KID_MODE, which itself defaults to on (fail
    closed)."""
    state_file = Path(os.environ.get(
        "DOTTY_KID_MODE_STATE", "/var/lib/dotty-bridge/state/kid-mode",
    ))
    try:
        value = state_file.read_text().strip().lower()
        if value in ("true", "1", "yes"):
            return True
        if value in ("false", "0", "no"):
            return False
    except OSError:
        pass
    return os.environ.get("DOTTY_KID_MODE", "true").lower() in ("1", "true", "yes")


_DASHBOARD_PORT = 8081


def _dashboard_url() -> str:
    """Base URL of the bridge dashboard, or "" when it can't be worked out."""
    explicit = os.environ.get("DOTTY_DASHBOARD_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    sibling = os.environ.get("BRIDGE_URL") or os.environ.get("VISION_BRIDGE_URL", "")
    parsed = urlparse(sibling)
    if not parsed.hostname:
        return ""
    return f"{parsed.scheme or 'http'}://{parsed.hostname}:{_DASHBOARD_PORT}"


def _behaviour_url() -> str:
    """Base URL of dotty-behaviour (:8090), or '' when unavailable."""
    explicit = os.environ.get("BEHAVIOUR_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    sibling = os.environ.get("VISION_BRIDGE_URL") or os.environ.get("BRIDGE_URL", "")
    parsed = urlparse(sibling)
    if not parsed.hostname:
        return ""
    port = parsed.port or 8090
    return f"{parsed.scheme or 'http'}://{parsed.hostname}:{port}"


def _report_to_behaviour(payload: dict) -> None:
    """Fire-and-forget POST of a voice_turn perception event to dotty-behaviour."""
    base = _behaviour_url()
    if not base:
        return
    body = json.dumps(
        {"device_id": "dotty", "name": "voice_turn", "data": payload}
    ).encode("utf-8")

    def _post() -> None:
        try:
            req = urllib.request.Request(
                base + "/api/perception/event",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=2).close()
        except Exception as exc:
            logger.bind(tag=TAG).debug(f"OpenAICompat behaviour voice_turn report failed: {exc}")

    threading.Thread(
        target=_post, name="dotty-behaviour-voice-turn", daemon=True,
    ).start()


def _report_to_dashboard(path: str, payload: dict) -> None:
    """Fire-and-forget POST to the bridge dashboard (same contract as PiVoiceLLM)."""
    base = _dashboard_url()
    if not base:
        return
    headers = {"Content-Type": "application/json"}
    token = os.environ.get("DOTTY_ADMIN_TOKEN", "").strip()
    if token:
        headers["X-Admin-Token"] = token
    body = json.dumps(payload).encode("utf-8")

    def _post() -> None:
        try:
            req = urllib.request.Request(
                base + path, data=body, headers=headers, method="POST",
            )
            urllib.request.urlopen(req, timeout=2).close()
        except Exception as exc:
            logger.bind(tag=TAG).debug(f"OpenAICompat dashboard report to {path} failed: {exc}")

    threading.Thread(
        target=_post, name="dotty-dashboard-report", daemon=True,
    ).start()


_META_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s+[A-Za-z_][A-Za-z0-9_ -]{0,30}:\s*.*|(?:TELEMETRY|SUBJECT)://.*)$",
    re.IGNORECASE,
)
_INLINE_META_RE = re.compile(r"\b(?:TELEMETRY|SUBJECT)://\S*", re.IGNORECASE)


def _scrub_metadata_stream(chunks):
    """Strip structured metadata lines (`- entity: ...`, `TELEMETRY://...`,
    `SUBJECT://...`) before they reach TTS while keeping line-by-line streaming."""
    buf = ""
    emitted_any = False

    def _clean_line(line: str) -> str:
        if _META_LINE_RE.match(line):
            return ""
        cleaned = _INLINE_META_RE.sub("", line)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip()
        return cleaned

    for chunk in chunks:
        if not chunk:
            continue
        buf += chunk
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            cleaned = _clean_line(line)
            if cleaned:
                yield (" " + cleaned) if emitted_any else cleaned
                emitted_any = True
    if buf:
        cleaned = _clean_line(buf)
        if cleaned:
            yield (" " + cleaned) if emitted_any else cleaned


def _last_user_text(dialogue) -> str:
    for msg in reversed(dialogue or ()):
        if msg.get("role") == "user":
            content = msg.get("content")
            if isinstance(content, str):
                return content.strip()
            if isinstance(content, list):
                parts = [
                    p.get("text", "")
                    for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                ]
                return " ".join(p for p in parts if p).strip()
    return ""


def _load_persona(path):
    """Read a persona markdown file and return its contents as a string."""
    if not path:
        return ""
    resolved = os.path.expanduser(path)
    if not os.path.isabs(resolved):
        # Relative paths resolve from the xiaozhi-server working directory,
        # which is /opt/xiaozhi-esp32-server inside the container.
        resolved = os.path.join(os.getcwd(), resolved)
    try:
        with open(resolved, "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        logger.bind(tag=TAG).warning(f"Persona file not found: {resolved}")
        return ""
    except Exception as exc:
        logger.bind(tag=TAG).warning(f"Failed to read persona file {resolved}: {exc}")
        return ""


class LLMProvider(LLMProviderBase):
    """OpenAI-compatible Chat Completions provider for xiaozhi-server.

    Speaks the standard /v1/chat/completions endpoint with streaming.
    Works out of the box with OpenAI, OpenRouter, Ollama, LM Studio,
    vLLM, and anything else that implements the same wire format.
    """

    def __init__(self, config):
        self.base_url = (config.get("url") or "").rstrip("/")
        if not self.base_url:
            raise ValueError(
                "OpenAICompat requires 'url' (e.g. https://api.openai.com/v1)"
            )
        self.api_key = config.get("api_key") or ""
        self.model = config.get("model") or ""
        if not self.model:
            raise ValueError("OpenAICompat requires 'model'")
        self.max_tokens = int(config.get("max_tokens", 256))
        self.temperature = float(config.get("temperature", 0.7))
        self.timeout = float(config.get("timeout", 60))

        # Load persona from file, fall back to inline system_prompt, then to
        # empty string (the top-level .config.yaml prompt: block will still be
        # injected by xiaozhi as a system message in the dialogue).
        persona_path = config.get("persona_file") or ""
        self._persona = _load_persona(persona_path)
        if not self._persona:
            self._persona = config.get("system_prompt") or ""

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def _build_messages(self, dialogue, kid_mode=None):
        """Convert the xiaozhi dialogue list into OpenAI messages.

        The dialogue already contains system/user/assistant messages from
        xiaozhi-server (including the top-level prompt: block as a system
        message).  We layer on:
          1. The persona from the markdown file (if any) as the first system
             message.
          2. The child-safety turn suffix appended to the final user message.

        ``kid_mode`` is the turn's toggle value; None reads it live.
        """
        if kid_mode is None:
            kid_mode = _read_kid_mode()
        # Local fork (80f191c): keep turn suffix empty so sweetheart-core
        # owns its own persona/prompt without per-turn suffix leakage.
        turn_suffix = ""
        messages = []

        # Persona system message comes first if we have one.
        if self._persona:
            messages.append({"role": "system", "content": self._persona})

        # Append the safety/format suffix (emoji-prefix rule + kid-mode filter +
        # length limits) to the final user turn. If the dialogue has no user
        # turn — e.g. a greeter/system-only injection where the last message is
        # system or assistant — fall back to the last message regardless of role
        # so the constraints still reach the model; if the dialogue is empty,
        # carry them in a standalone system message. Without this, a no-user-turn
        # request runs completely unconstrained (no emoji, no kid-mode filter).
        last_user_idx = None
        for i, msg in enumerate(dialogue):
            if msg.get("role") == "user":
                last_user_idx = i
        suffix_idx = last_user_idx if last_user_idx is not None else len(dialogue) - 1

        for i, msg in enumerate(dialogue):
            role = msg.get("role", "user")
            if role == "system":
                continue
            content = msg.get("content", "")
            if i == suffix_idx:
                content = content + turn_suffix
            messages.append({"role": role, "content": content})

        if suffix_idx < 0:  # empty dialogue — nothing to append to
            messages.append({"role": "system", "content": turn_suffix})

        return messages

    def _headers(self):
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "X-Dotty-Voice": "true",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _completions_url(self):
        # Support both "https://api.openai.com/v1" and
        # "https://api.openai.com/v1/" — normalize before appending.
        base = self.base_url.rstrip("/")
        # If the user already included /chat/completions, use as-is.
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def _chunk_sentences(self, text):
        """Split text on sentence boundaries for TTS-friendly yielding."""
        text = (text or "").strip()
        if not text:
            return []
        pieces = [p.strip() for p in _SENTENCE_BOUNDARY.split(text)]
        return [p for p in pieces if p]

    # ------------------------------------------------------------------
    # streaming response (primary path)
    # ------------------------------------------------------------------

    def _response_stream(self, messages):
        """The model stream with metadata scrubbed and the leading-face
        contract applied (#168): exactly one supported face at the head of
        the first chunk, near-miss emoji mapped onto the supported set."""
        return enforce_face_stream(_scrub_metadata_stream(self._raw_stream(messages)))

    def _raw_stream(self, messages):
        """POST to /v1/chat/completions with stream=true, yield chunks."""
        logger.bind(tag=TAG).info(f"Sending messages to LLM: {json.dumps(messages, ensure_ascii=False)}")
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "stream": True,
        }
        try:
            resp = requests.post(
                self._completions_url(),
                json=payload,
                headers=self._headers(),
                timeout=self.timeout,
                stream=True,
            )
            resp.raise_for_status()
        except requests.exceptions.Timeout:
            logger.bind(tag=TAG).warning("OpenAICompat timeout on connect")
            yield f"{FALLBACK_EMOJI} Sorry, I'm thinking too slowly right now."
            return
        except requests.exceptions.ConnectionError:
            logger.bind(tag=TAG).error(
                f"OpenAICompat unreachable: {self._completions_url()}"
            )
            yield f"{FALLBACK_EMOJI} My brain is offline. Check the LLM endpoint."
            return
        except requests.exceptions.HTTPError as exc:
            logger.bind(tag=TAG).error(f"OpenAICompat HTTP error: {exc}")
            yield f"{FALLBACK_EMOJI} My brain returned an error."
            return
        except Exception:
            logger.bind(tag=TAG).exception("OpenAICompat request error")
            yield f"{FALLBACK_EMOJI} Something went wrong, please try again."
            return

        full_text = []

        try:
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                # SSE format: lines prefixed with "data: "
                if line.startswith("data: "):
                    data_str = line[6:]
                else:
                    # Some endpoints omit the "data: " prefix — try raw.
                    data_str = line

                if data_str.strip() == "[DONE]":
                    break

                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                # Extract content delta from the standard SSE chunk format.
                choices = data.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content") or ""
                if not content:
                    continue

                full_text.append(content)
                # Leading whitespace and the face emoji are handled by
                # enforce_face_stream in _response_stream.
                yield content

        except requests.exceptions.ChunkedEncodingError:
            logger.bind(tag=TAG).warning("OpenAICompat stream interrupted")
        except Exception:
            logger.bind(tag=TAG).exception("OpenAICompat stream error")

        # If we never yielded anything, emit a fallback.
        if not full_text or not "".join(full_text).strip():
            yield f"{FALLBACK_EMOJI} (no response)"

    # ------------------------------------------------------------------
    # public interface (called by xiaozhi-server)
    # ------------------------------------------------------------------

    def _on_filter_hit(self, tier, match):
        # Local logging only — the Prometheus counter / safety ring live in
        # the bridge container, which this provider can't reach.
        logger.bind(tag=TAG).warning(
            f"OpenAICompat content-filter hit tier={tier} "
            f"pattern={match.group()!r} — turn replaced"
        )

    def response(self, session_id, dialogue, **kwargs):
        """Generate a response.  Yields string chunks.

        Uses streaming by default.  The interface matches LLMProviderBase.
        #157: in kid mode the stream is wrapped in the shared blocked-content
        filter (full-turn buffered, so nothing reaches TTS before the complete
        response is checked; a hit replaces the whole turn; a filter error
        fails closed). The face enforcement inside _response_stream runs
        first, so the filter sees — and preserves — the leading-emoji
        contract. Together this is textUtils.guard_tts_stream.

        Kid mode is read from the live toggle once per turn, so the prompt
        suffix and the output filter always agree.
        """
        kid_mode = _read_kid_mode()
        messages = self._build_messages(dialogue, kid_mode)
        user_text = _last_user_text(dialogue)
        started = time.monotonic()
        spoken: list[str] = []
        error_msg: str | None = None
        try:
            for chunk in filter_tts_stream(
                self._response_stream(messages),
                kid_mode,
                on_hit=self._on_filter_hit,
            ):
                spoken.append(chunk)
                yield chunk
        except Exception as exc:
            error_msg = str(exc)
            raise
        finally:
            turn_payload = {
                "request_text": user_text,
                "response_text": "".join(spoken),
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error": error_msg,
            }
            _report_to_dashboard("/api/voice/turn", turn_payload)
            if turn_payload["response_text"]:
                _report_to_behaviour(turn_payload)
