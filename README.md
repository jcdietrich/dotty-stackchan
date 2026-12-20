> [!WARNING]
> ## 🧊 This project is on ice
>
> **Development is paused because my StackChan has developed a battery/power issue.** I may pick it back up if I can fix the hardware.
>
> **Dotty is in pretty good shape as it stands**, and I hope it's a useful starting point for anyone building their own self-hosted StackChan assistant. Fork away. Issues and PRs may go unanswered while the project is on hold.

<p align="center">
  <img src="docs/assets/dotty-hero.svg" alt="Dotty mascot" width="200">
</p>

# Dotty

**Your self-hosted [StackChan](https://github.com/m5stack/StackChan) robot assistant: kid-minded by default, hackable by design, private by architecture.**

> **Status:** a hobby project with one maintainer, built with heavy AI assistance ([AI_TRANSPARENCY.md](./AI_TRANSPARENCY.md)). It runs end to end on the maintainer's own robot and server, but nobody has verified it on anyone else's hardware yet, and config can still change between releases. Known problems are in the [issue tracker](https://github.com/BrettKinny/dotty-stackchan/issues); bug reports and "this didn't work for me" issues are welcome.

Dotty is a Home Assistant OS-native voice and behaviour stack for the M5Stack StackChan desktop robot. Open-source firmware runs on the robot, and a single slim Home Assistant App (`hassio/dotty/`) bundles [xiaozhi-esp32-server](https://github.com/xinnan-tech/xiaozhi-esp32-server) and `dotty-behaviour` (exposing **Dotty StackChan** as a native Home Assistant device via MQTT Discovery on `core_mosquitto`). Speech-to-text and text-to-speech are offloaded to Home Assistant's native **Whisper** (`core_whisper`) and **Piper** (`core_piper`) Wyoming add-ons, while the LLM is pluggable via any OpenAI-compatible API (e.g. Sweetheart Core, Ollama, or OpenRouter).

Out of the box, Dotty runs in **Kid Mode**. The persona and Kid Mode rules steer replies toward age-appropriate topics, and a blocked-words filter replaces a matching LLM reply before it is spoken. The filter is a backstop that can be bypassed, not a safety guarantee or a substitute for supervision. Turn Kid Mode off for a general-purpose assistant.

## Why I built this

I didn't want a camera and microphone running in my house unless I could host the whole stack myself and understand how every part of it works. Off-the-shelf voice assistants fail on both counts. Your audio leaves the house, the model is a black box, and you're stuck trusting a vendor's privacy policy for as long as you use it.

Dotty is my attempt at one that passes. Every component runs on hardware I own, and every piece is documented and can be swapped out. The only thing that can leave my network is an LLM call I've chosen to send out, and a config change swaps even that for a local model. It's also meant to be fun: a friendly desktop robot for the kids, and a hobby project I can keep building on.

## AI transparency

**Yes, Dotty is built with AI assistance, and I'm open about it.** Coding agents help me write the code, draft the docs and triage issues. That's a deliberate choice, not something I'm hiding. The rule: **anything an AI agent authors is acknowledged as such** (model-named `Co-Authored-By:` trailers, AI-assisted PR notes, marked AI-drafted docs), with a human reviewing and accountable for everything that lands.

Full policy: [`AI_TRANSPARENCY.md`](./AI_TRANSPARENCY.md).

## Features

- **Kid Mode (on by default):** age-appropriate replies through the persona and Kid Mode rules, backed by a blocked-words filter on every LLM voice reply ([#157](https://github.com/BrettKinny/dotty-stackchan/issues/157)). If the filter itself fails, the reply is replaced rather than spoken. Speech the server pushes directly (the proactive greeter, admin `say`) does not pass through the filter. It can still be bypassed and is not a substitute for supervision. See [`docs/kid-mode.md`](./docs/kid-mode.md).
- **Wyoming ASR & TTS offload:** Reuses Home Assistant's native **Whisper** (`core_whisper`) and **Piper** (`core_piper`) add-ons over the internal HAOS network, with baked-in ONNX Runtime SileroVAD (`SileroOnnx`) and zero PyTorch inside the Dotty container.
- **Streaming replies:** the voice provider streams the model's reply into Wyoming Piper sentence by sentence, so Dotty starts talking before the whole answer is written.
- **Face expressions:** every reply starts with an emoji that the firmware turns into a face (smile, laugh, sad, surprise, thinking, angry, love, sleepy, neutral). The server makes sure each reply leads with exactly one face the firmware supports.
- **States, toggles and LEDs:** six states (`idle / talk / story_time / security / sleep / dance`) plus two independent toggles (`kid_mode`, `smart_mode`), all owned by the firmware StateManager and shown on the 12-pixel LED ring. See [`docs/modes.md`](./docs/modes.md).
- **Privacy sleep:** in `sleep`, the firmware turns off face detection, voice processing and wake-word detection. Only a head touch or an explicit dashboard state change wakes it, not a face or a voice. This stops the normal camera and microphone paths; it is not a hardware power cut.
- **Native Home Assistant device (MQTT Discovery):** auto-discovers `core_mosquitto` and exposes 14 native HA entities (`select.dotty_state`, `switch.dotty_kid_mode`, `switch.dotty_smart_mode`, `text.dotty_say`, `select.dotty_avatar_skin`, `number.dotty_volume`, `button.dotty_take_photo`, `button.dotty_abort`, connectivity/listening/face/head-pet binary sensors, `sensor.dotty_last_event`, and `sensor.dotty_last_response` with timestamp + full response `text` attribute). Bedtime/naptime schedules and dashboards run natively in Home Assistant automations and Lovelace (see [`hassio/dotty/DOCS.md`](./hassio/dotty/DOCS.md)).
- **Vision:** the robot's camera can take a photo for a vision model to describe via `dotty-behaviour`'s `/api/vision/explain` endpoint (configurable for local or cloud OpenAI-compatible vision endpoints).
- **Calendar context:** optional calendar integration adds upcoming events to the conversation.
- **Hackable:** every seam can be swapped: LLM endpoint, Wyoming ASR/TTS host & voice, persona, dances, and songs.

## States, Toggles & LEDs

Behaviour is **one of six states** (`idle / talk / story_time / security / sleep / dance`) plus two independent toggles (`kid_mode`, `smart_mode`), all owned by the firmware StateManager. Voice phrases, camera events and dashboard controls all go through it. Bench checks are tracked in [#38](https://github.com/BrettKinny/dotty-stackchan/issues/38).

> Note: `firmware/` is a release pointer, not the active development checkout. The pinned build (`fw-v1.3.5`, `c074907`) includes the StateManager, but later fixes may only be on the active fork, so check your actual revision. See "Firmware iteration" in [`CLAUDE.md`](./CLAUDE.md) and the submodule note in [`docs/modes.md`](./docs/modes.md).

The 12-pixel LED ring shows the current state at a glance. **Left ring pixels 0-5 are the state arc.** All six show the state colour, matching the dashboard's state buttons:

|   | State |
|---|---|
| ⚫ | `idle`: ambient awareness; ring off. Default. |
| 🟢 | `talk`: in a conversation. |
| 🟠 | `story_time`: a long-running interactive story. |
| ⚪ | `security`: watching the room (1 Hz white flash). |
| 🔵 | `sleep`: privacy sleep (see Features). Wake by head touch or a dashboard state change. |
| 🟣 | `dance`: rainbow sweep and choreography. |

On the right ring, **pixel 6 (top) is the face light**: yellow when a face is detected, green once it has been recognised. **Pixels 8 and 9 are the toggle lights** for kid_mode (salmon pink) and smart_mode (orange), and **pixel 11 (bottom) lights red while it's your turn to speak**. Pixels 7 and 10 are reserved and stay off. Seeing a face moves Dotty from `idle` to `talk`; recognising who it is runs alongside and feeds the conversation.

> Older firmware from before the StateManager (the historical `35f701a` pin) uses pixels 6 and 11 differently: 6 is a green microphone light and 11 a red camera light. The pinned and current firmware use the layout above.

Full state list, colour palette, transition diagram and how each state is implemented: [`docs/modes.md`](./docs/modes.md).

## Home Assistant dashboard & controls

Dotty appears natively under **Settings → Devices & services → MQTT → Dotty StackChan** with 14 entities for state switching, Kid/Smart Mode toggles, `text.dotty_say`, avatar skin, volume, camera photo, stop speaking, live presence/listening sensors, and `sensor.dotty_last_response` (timestamp + full spoken reply in the `text` attribute). Ready-to-paste Lovelace card and bedtime automation YAML live in [`hassio/dotty/DOCS.md`](./hassio/dotty/DOCS.md).

<p align="center">
  <img src="docs/assets/dashboard-light.png" alt="Dotty dashboard, light theme" width="48%">
  &nbsp;
  <img src="docs/assets/dashboard-dark.png" alt="Dotty dashboard, dark theme" width="48%">
</p>

## Reference deployment

- **Hardware:** M5Stack StackChan (CoreS3 + servo kit), running firmware built from the [`BrettKinny/StackChan`](https://github.com/BrettKinny/StackChan) fork of `m5stack/StackChan`.
- **Host:** Home Assistant OS running the **Dotty StackChan** App (`hassio/dotty/`, `amd64` + `aarch64`) alongside Home Assistant's **Whisper** (`core_whisper`) and **Piper** (`core_piper`) add-ons.
- **LLM:** Any OpenAI-compatible endpoint configured in the App options (e.g. Sweetheart Core, Ollama, or OpenRouter).

## What runs where

| Component | Host | Notes |
|---|---|---|
| StackChan (device) | ESP32-S3 on the desk | Firmware from the `BrettKinny/StackChan` fork (see `SETUP.md`) |
| Dotty StackChan App | Home Assistant OS | Single `python:3.12-slim` container (~163 MB RAM): `xiaozhi-esp32-server` (:8000/:8003) and `dotty-behaviour` (:8090 + HA MQTT Discovery) |
| Mosquitto (`core_mosquitto`) | Home Assistant OS | Native HA MQTT broker auto-discovered via Supervisor `services: ["mqtt:want"]` |
| Whisper (`core_whisper`) | Home Assistant OS | Native HA Wyoming ASR add-on (`core-whisper:10300`) |
| Piper (`core_piper`) | Home Assistant OS | Native HA Wyoming TTS add-on (`core-piper:10200`) |
| Admin workstation | any LAN box | Firmware builds/flashing and local unit tests |

## Get it running

This repository is a **Home Assistant App repository** (multi-arch `amd64` + `aarch64`):

1. Install and start Home Assistant's official **Whisper** (`core_whisper`) and **Piper** (`core_piper`) add-ons.
2. *(Optional)* Stage Dotty's custom `en_US-bobby-medium` Piper voice into `/share/piper/` with `python3 scripts/stage-haos-piper-voice.py --dest /share/piper` and restart `core_piper`.
3. In Home Assistant, open **Settings → Apps → App Store → Repositories** and add `https://github.com/jcdietrich/dotty-stackchan`.
4. Install **Dotty StackChan**, configure `host_ip` (HAOS LAN IP reachable by StackChan WiFi), `llm_url`, `llm_model`, and `llm_api_key`, and start the App.
5. Full HAOS setup, `/share/dotty/` overrides, and network notes live in [`hassio/dotty/DOCS.md`](./hassio/dotty/DOCS.md).

Then:

- [`docs/quickstart.md`](./docs/quickstart.md): from flashing StackChan to your first voice turn on HAOS.
- [`docs/troubleshooting.md`](./docs/troubleshooting.md): look up a symptom to find common (and obscure) failures.

This repository also ships an independent Home Assistant App, **Jane MQTT Camera Bridge** ([`hassio/jane-camera-bridge/`](./hassio/jane-camera-bridge/)), which gives Jane bi-directional MQTT PTZ control, on-demand stills, and throttled motion/person stills over Home Assistant Tapo cameras with **zero dependency on Dotty**. See [`hassio/jane-camera-bridge/DOCS.md`](./hassio/jane-camera-bridge/DOCS.md) and [`hassio/jane-camera-bridge/README.md`](./hassio/jane-camera-bridge/README.md).

## Support

Questions, bugs, or "this didn't work for me": [open a GitHub issue](https://github.com/BrettKinny/dotty-stackchan/issues). That's the best way to reach me. Occasional updates also go up on [r/stackchan](https://www.reddit.com/r/stackchan/).

## Deeper reference

For what the stack *is* underneath (hardware specs, protocol docs, model facts, and features we aren't using), see [`docs/`](./docs/README.md):

- [docs/architecture.md](./docs/architecture.md): end-to-end data flow, topology, deployment files, admin surface, perception bus, threat model.
- [docs/hardware.md](./docs/hardware.md): the M5Stack StackChan body, firmware lineage and on-device MCP tool catalogue.
- [docs/voice-pipeline.md](./docs/voice-pipeline.md): xiaozhi-esp32-server internals, SileroOnnx VAD, Wyoming Whisper ASR, and Wyoming Piper TTS.
- [docs/protocols.md](./docs/protocols.md): Xiaozhi WS framing, MCP over WS, the dashboard HTTP API, the emotion channel.
- [docs/modes.md](./docs/modes.md): states, the LED contract and the transition diagram, with what has shipped and what is planned.
- [docs/latent-capabilities.md](./docs/latent-capabilities.md): features upstream supports that we aren't using yet.
- [docs/references.md](./docs/references.md): upstream URLs, model cards, licences.

## References

- xiaozhi-esp32-server: https://github.com/xinnan-tech/xiaozhi-esp32-server
- xiaozhi-esp32 firmware (upstream): https://github.com/78/xiaozhi-esp32
- StackChan (hardware + open firmware): https://github.com/m5stack/StackChan
- Emotion protocol: https://xiaozhi.dev/en/docs/development/emotion/
