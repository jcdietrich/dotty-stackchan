---
title: Voice Pipeline
description: xiaozhi-esp32-server pipeline stages -- VAD, ASR, LLM proxy, and TTS.
---

# Voice pipeline — xiaozhi-esp32-server

## TL;DR

- **Server** is `xinnan-tech/xiaozhi-esp32-server` running in Docker on a Linux host. Plugin-based: each of VAD, ASR, LLM, TTS, Memory, Intent is a swappable provider picked via `data/.config.yaml`'s `selected_module:` block.
- Our live pipeline: **SileroVAD** (speech-end) → **FunASR SenseVoiceSmall** (or **WhisperLocal**, or the opt-in no-torch **SenseVoiceOnnx**) (ASR, pinned to English) → **PiVoiceLLM** custom provider (current default — `docker exec -i dotty-pi pi --mode rpc` over stdio, brain is the `dotty-pi` container) or **OpenAICompat** (alternate — points straight at any OpenAI-compatible endpoint) → **LocalPiper** en_GB-cori-medium (TTS; EdgeTTS / StreamingEdgeTTS as alternates).
- The xiaozhi container also runs a perception relay (`EventTextMessageHandler`) that forwards firmware `face_detected` / `face_lost` / `sound_event` / `state_changed` frames to `dotty-behaviour`'s `/api/perception/event`.
- **Emotion** is not a pipeline stage — it's extracted post-hoc from the LLM's emoji prefix and emitted as a separate WS frame. See [protocols.md](./protocols.md#emotion-protocol).
- Custom providers are mounted into the container via Docker volumes at `/opt/xiaozhi-esp32-server/core/providers/{asr,tts,llm}/…`. They override the baked-in files at module-import time.
- **Lots of upstream features are unused** — voiceprint speaker-ID, VLLM vision, knowledge-base RAG, PowerMem, multi-user routing. See [latent-capabilities.md](./latent-capabilities.md#voice-pipeline-unused).

## Provider catalog (upstream)

From the `xinnan-tech/xiaozhi-esp32-server` README (see [references.md](./references.md#voice)):

| Stage | Provider options |
|---|---|
| **VAD** | SileroVAD (local, free) |
| **ASR (local)** | FunASR, SherpaASR, SenseVoiceOnnx (our opt-in no-torch int8 sherpa-onnx provider, #135) |
| **ASR (cloud)** | FunASRServer, Volcano Engine, iFLYTEK, Tencent Cloud, Alibaba Cloud, Baidu Cloud, OpenAI |
| **LLM** | OpenAI-compatible (Alibaba Bailian, Volcano, DeepSeek, Zhipu, Gemini, iFLYTEK), Ollama, Dify, FastGPT, Coze, Xinference, HomeAssistant |
| **VLLM** (vision) | Alibaba Bailian, Zhipu ChatGLM |
| **TTS (local)** | FishSpeech, GPT_SOVITS_V2/V3, Index-TTS, PaddleSpeech |
| **TTS (cloud)** | EdgeTTS, iFLYTEK, Volcano, Tencent, Alibaba, CosyVoice, OpenAI TTS |
| **Memory** | mem0ai, PowerMem, mem_local_short, nomem |
| **Intent** | intent_llm, function_call, nointent |
| **Knowledge base** | RagFlow |

**What we use:** SileroVAD + FunASR (patched) + custom PiVoiceLLM + LocalPiper (or EdgeTTS on rollback). Every other row is unused.

## Our deployed stages

### VAD — SileroVAD

SileroVAD v6.x, JIT model ~2 MB, runs on the server CPU, <1 ms per chunk in practice. 8 kHz or 16 kHz sample rates supported; xiaozhi-server uses 16 kHz to match the device Opus stream.

Tunables live under `VAD.SileroVAD.*` in `data/.config.yaml`:

| Tunable | Meaning | Our value |
|---|---|---|
| `min_silence_duration_ms` | Silence length after speech to call it "end" | 700 |
| `threshold` | Speech-confidence threshold (0–1) | upstream default |
| `speech_pad_ms` | Extra audio captured either side of detected speech | upstream default |
| `neg_threshold` | Below-this-probability = definitely silence | upstream default |

Known limit: **whispered speech under-triggers**. If the robot stops responding to a quieter speaker, this is the first thing to check.

### ASR — FunASR SenseVoiceSmall (patched)

Model: `FunAudioLLM/SenseVoiceSmall` on HuggingFace. From the model card:

- Supports 50+ languages total; the five *tested* languages are Mandarin (`zh`), Cantonese (`yue`), English (`en`), Japanese (`ja`), Korean (`ko`). Plus `nospeech`.
- Parameter count ~= Whisper-Small.
- **70 ms to process 10 s of audio — 15× faster than Whisper-Large, 5× faster than Whisper-Small.**
- Non-autoregressive end-to-end architecture (fast, no decode loop).

**Our patch.** Upstream `fun_local.py` hardcodes `language="auto"`, which mis-detects short or unclear English as Korean or Japanese. The repo-hosted `fun_local.py` adds a `language` config key (read from `ASR.FunASR.language` in `.config.yaml`) and passes it through to `model.generate`. We set `language: en`.

Deployment: mounted as a file-level override at `/opt/xiaozhi-esp32-server/core/providers/asr/fun_local.py`.

**Model assets.** `make fetch-models` downloads the five files SenseVoiceSmall needs into `models/SenseVoiceSmall/`: `model.pt`, `config.yaml`, `configuration.json`, `am.mvn`, and the SentencePiece tokenizer `chn_jpn_yue_eng_ko_spectok.bpe.model`. The tokenizer asset is load-bearing — without it funasr fails to build with `sentencepiece … bpemodel=None` and the container crash-loops (issue #124). `make doctor` size-checks each of these.

### ASR — SenseVoiceOnnx (sherpa-onnx int8, opt-in) (#135)

Same SenseVoiceSmall model family as the FunASR provider above, but run through the **sherpa-onnx / ONNX Runtime** int8 export instead of FunASR's PyTorch path — **no `torch` dependency**, and the on-disk model is ~230 MB versus the ~900 MB `model.pt`. This makes it the better fit for Pi-class / low-RAM hosts. It coexists with FunASR, which stays the no-GPU default; flipping the default to this provider is a separate, benchmark-gated follow-up (#135).

- **Select:** `selected_module.ASR: SenseVoiceOnnx` in `.config.yaml` (type `sensevoice_onnx`).
- **Provider:** mounted as a file-level override at `/opt/xiaozhi-esp32-server/core/providers/asr/sensevoice_onnx.py`.
- **Model assets:** `make fetch-models` downloads `model.int8.onnx` + `tokens.txt` into `models/SenseVoiceSmall-onnx/`; `make doctor` size-checks them.
- **Language:** `language: en` is preserved — sherpa-onnx takes the language natively, so no English-pin patch is needed.
- **RTF (CPU):** measured on the Docker host (Intel i5-3570, 4-core, 2012-era — *weaker* than the Pi-5 target, so a conservative floor) on a 7.15 s English utterance: **RTF ≈ 0.12 at `num_threads: 2`** (~8× real-time), 0.23 at 1 thread. Comfortably real-time without a GPU. (Transcript verified correct.) The Pi 5 / RK3588-class A76 number the issue targets (~0.05–0.10) is still pending and gates the eventual default-flip; the provider logs an `ASR-RTF` line per utterance so the on-target figure can be read straight from production logs after deploy.

### LLM — `OpenAICompat`

Custom provider at `custom-providers/openai_compat/openai_compat.py`. Talks directly to any OpenAI-compatible `/v1/chat/completions` endpoint configured via HAOS App options (`llm_url`, `llm_model`, `llm_api_key` — e.g. Sweetheart Core, Ollama, or OpenRouter). Enforces the leading face emoji and Kid Mode output safety filter.

### Perception relay (xiaozhi → dotty-behaviour)

`custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` adds an `EventTextMessageHandler` that intercepts firmware `event` frames over the WS and POSTs each one to `dotty-behaviour`'s `/api/perception/event`. This is what feeds the `dotty-behaviour` perception consumers — see [architecture.md](./architecture.md#perception-event-bus).

### TTS — Wyoming Piper (`core_piper`)

**Active: Wyoming TTS (`custom-providers/tts/wyoming_tts.py`).**
- Connects over the internal HAOS network to Home Assistant's **Piper** add-on (`core-piper:10200`) using the Wyoming TCP protocol (`synthesize` → `audio-start` / `audio-chunk` / `audio-stop`).
- Default voice: `en_US-bobby-medium` (staged into HAOS `/share/piper/` via `scripts/stage-haos-piper-voice.py` so `wyoming-piper` discovers it alongside its built-in voices).
- Pure-stdlib stateful streaming resampler converts Piper's PCM (typically 22,050 Hz) to the StackChan's negotiated Opus rate (24,000 Hz) in 60 ms frames with zero `numpy`/`scipy` dependency, and aborts the TCP stream immediately on barge-in.
- Missing voices fail loudly with an explicit error (no silent fallback to another voice).
- Runs fully offline on HAOS with zero TTS model RAM inside the Dotty container.

### VAD — `SileroOnnx`

Custom provider at `custom-providers/vad/silero_onnx.py` backed by `onnxruntime` and the baked-in `silero_vad.onnx` (`v5.1.2`), eliminating PyTorch (~2+ GB) from the Dotty container.

### ASR — Wyoming Whisper (`core_whisper`)

Custom provider at `custom-providers/asr/wyoming_asr.py` connecting over TCP to Home Assistant's **Whisper** add-on (`core-whisper:10300`), reusing the existing HAOS Whisper instance with zero ASR RAM inside Dotty.

## Custom provider mechanism

xiaozhi-server discovers providers by module path. `selected_module.TTS: LocalPiper` resolves to `core/providers/tts/piper_local` (snake_case of the module dir), and the server imports its class. Docker volume-mounting a local file *over* the container's baked-in file is therefore enough to patch or replace a provider — no image rebuild required for single-file overrides.

**Implication for upgrades.** When the upstream image changes, the mount still works as long as:
1. The provider-directory convention hasn't changed.
2. The provider base-class signature hasn't changed.

Both of those do occasionally break on upstream major bumps. Pin the image tag in `docker-compose.yml` and test an upgrade on a branch before merging.

## Emotion handling inside the pipeline

xiaozhi-server doesn't run an emotion classifier. It **strips the leading emoji** from the LLM response text, maps it to an emotion identifier from the Xiaozhi emotion catalog (see [protocols.md](./protocols.md#emotion-protocol)), and emits two separate WS frames to the device:
- `{"type":"llm","emotion":"…","text":"😊"}`
- `{"type":"tts","state":"sentence_start","text":"Sure, the weather…"}`

The TTS provider receives text **with the emoji already stripped**. The device receives the emotion and sets the face animation; the speaker plays the clean text.

**Wire consequence**: the text reaching emotion dispatch must begin with an allowed emoji. On PiVoiceLLM, the system-prompt rules request one and `_enforce_leading_emoji()` guarantees an allowed prefix, using neutral `😐` when the model omits it. Only `personas/pi_voice.md` and those rules form pi's system prompt; `.config.yaml`'s system prompt is not forwarded on this path. See [protocols.md](./protocols.md#emotion-protocol).

**Note — we don't use SenseVoice's built-in SER.** The model card advertises speech emotion recognition and audio-event detection (bgm / applause / laughter / crying / coughing / sneezing). xiaozhi-server's FunASR provider returns only the transcription text; the SER/AED fields aren't piped through. That's a genuine latent capability — see [latent-capabilities.md](./latent-capabilities.md#voice-pipeline-unused).

## See also

- [protocols.md](./protocols.md#xiaozhi-websocket) — how audio gets in and out (and the `/api/perception/event` wire format).
- [../hassio/dotty/DOCS.md](../hassio/dotty/DOCS.md) — HAOS App configuration and Wyoming add-on setup.
- [latent-capabilities.md](./latent-capabilities.md#voice-pipeline-unused) — unused upstream features.
- [references.md](./references.md#voice) — all upstream voice-stack links.

Last verified: 2026-05-17.
