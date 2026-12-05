---
title: Home Assistant App Packaging for Dotty StackChan - Plan
type: feat
date: 2026-12-05
artifact_contract: ce-unified-plan/v1
artifact_readiness: implementation-ready
product_contract_source: ce-plan-bootstrap
execution: code
---

# Home Assistant App Packaging for Dotty StackChan - Plan

## Goal Capsule

- **Objective:** Package `dotty-stackchan` as a self-contained Home Assistant App loadable directly from `https://github.com/jcdietrich/dotty-stackchan` on HAOS, running `xiaozhi-esp32-server`, `dotty-behaviour`, and `bridge.py` inside one multi-arch container with HA Ingress dashboard access and persistent storage.
- **Authority hierarchy:** Product Contract `R<N>` rules govern behavior; Planning Contract `KTD<N>` rules govern implementation mechanisms within those constraints; Implementation Units `U<N>` carry unit-local execution detail and override neither.
- **Execution profile:** Multi-unit packaging, config translation, s6-overlay supervision, and targeted FastAPI/OTA integration fixes. Execute units in dependency order (`U1`/`U5` → `U2` → `U3` → `U4` → `U6`).
- **Stop conditions:** Stop and escalate if the pinned `xiaozhi-esp32-server` base image fails to build on either `amd64` or `arm64`, if `IngressRewriteMiddleware` breaks existing `bridge.py` CSRF or HTMX tests, or if `ruff`/`pytest` CI gates fail outside planned scope.
- **Tail ownership:** The implementer verifies all unit test suites, runs `scripts/sync-haos.sh --check`, and leaves standalone Docker Compose deployments untouched.

---

## Product Contract

### Summary

Package Dotty StackChan as a Home Assistant App repository so HAOS users can add `https://github.com/jcdietrich/dotty-stackchan` in the Home Assistant App Store and run the voice server, behaviour daemon, and admin dashboard in one container. The App follows the `sweetheart-core` multi-service HAOS pattern with a GHCR multi-arch base image, a thin local HAOS build, automatic first-boot model provisioning, and Home Assistant Ingress sidebar integration.

### Problem Frame

Today `dotty-stackchan` deploys as separate Docker Compose containers (`xiaozhi-esp32-server`, `dotty-behaviour`, and `bridge.py`) with manual host bind-mounts, host-specific `.env` and `data/.config.yaml` editing, and `Makefile`-driven model downloads. Running Dotty alongside Sweetheart Core on Home Assistant OS requires an official HA App repository layout, single-container process supervision, persistent `/data` storage, HA UI configuration, and Ingress-compatible dashboard routing so hardware on the LAN can connect without maintaining a separate Docker host.

### Requirements

**Repository and Packaging**

- R1. The repository root exposes valid Home Assistant App repository metadata (`repository.json` and `repository.yaml`) pointing to `https://github.com/jcdietrich/dotty-stackchan` so HAOS discovers the `dotty` App directly from the repo URL.
- R2. The App bundles three services inside one multi-arch (`amd64` and `aarch64`) container: `xiaozhi-esp32-server` (`:8000` WS, `:8003` HTTP/OTA), `dotty-behaviour` (`:8090`), and `bridge.py` (`:8081`), excluding `dotty-pi` and requiring no Docker socket access.
- R3. The App uses a GitHub Actions-built multi-arch GHCR base image (`ghcr.io/jcdietrich/dotty-base:{arch}`) plus a thin local HAOS `Dockerfile` that copies a synced `hassio/dotty/app/` mirror maintained by a repo sync script.
- R4. Standalone Docker Compose deployments (`docker-compose.yml.template`, `compose.all-in-one.yml`, `bridge/docker-compose.yml`, `dotty-behaviour/docker-compose.yml`) continue working without regression.

**Configuration, Storage, and Model Provisioning**

- R5. HA App options (`/data/options.json`) configure the advertised LAN host IP, timezone, ASR module (`FunASR` or `WhisperLocal`), TTS module (`LocalPiper`, `OpenaiCompatTTS`, `EdgeTTS`, or `StreamingEdgeTTS`), Piper voice, OpenAI-compatible TTS settings, OpenAI-compatible LLM settings (defaulting to Sweetheart Core), narrative LLM settings, optional VLM/OpenRouter API keys, optional admin token, and optional `repo_url`.
- R6. All mutable runtime state (toggle state files, `brain.db`, greeter state, `household.yaml`, NDJSON logs, secrets, OTA firmware `.bin` artifacts, and downloaded model weights) persists under `/data/dotty/` across App upgrades.
- R7. Missing ASR (`SenseVoiceSmall` or `whisper-small.en-ct2`) and `LocalPiper` model weights auto-download on first boot into `/data/dotty/models/` with atomic writes and size validation, while supporting independent per-subdirectory overrides in `/share/dotty/models/` without clobbering baked-in `SileroVAD`.
- R8. An optional drop-in `/share/dotty/.config.yaml` overrides the generated Xiaozhi configuration with a logged warning and pre-flight YAML validation; an optional `/data/dotty/.env.extra` appends custom environment overrides.
- R9. An optional `repo_url` pulls the latest application code into `/app` on startup with credential-scrubbed logs and fail-open fallback to the pre-baked `/app` code when offline or unreachable.

**Networking, Security, and Home Assistant Ingress**

- R10. The admin dashboard (`bridge.py` at `/ui`) is accessible through Home Assistant Ingress (`ingress: true`, `ingress_port: 8081`, `ingress_entry: /ui`) with working static assets, HTMX requests, CSRF-protected forms, redirects, and live perception SSE updates, without altering standalone non-Ingress behavior.
- R11. StackChan hardware on LAN WiFi can reach OTA (`:8003/xiaozhi/ota/`), firmware downloads (`:8003/xiaozhi/ota/download/...`), WebSocket (`:8000/xiaozhi/v1/`), and vision explain (`:8090/api/vision/explain`) using the configured or auto-detected LAN IP rather than a container bridge IP.
- R12. Startup auto-generates and persists `DOTTY_ADMIN_TOKEN` (when unset in options) and `DOTTY_CSRF_SECRET` under `/data/dotty/secrets/`, sharing `DOTTY_ADMIN_TOKEN` across all three services so `/xiaozhi/admin/*` is authenticated out of the box and dashboard CSRF tokens survive App restarts.

### Scope Boundaries

- **Excluded from this App:** `dotty-pi` Node.js agent runtime and `/var/run/docker.sock` mounting; firmware compilation/flashing inside HAOS; bundled observability stack (Grafana, Loki, Prometheus — existing `/metrics` endpoints remain exposed for external scraping).
- **Unchanged workflows:** Existing standalone Docker Compose files and Unraid deployment scripts remain intact.

#### Deferred to Follow-Up Work

- Live-reloading `kid_mode` inside `OpenAICompat` and `dotty-behaviour` without restart (currently read at startup/hardcoded in upstream modules).
- Wiring a turn-completion event producer into `bridge.py` `_dashboard_event_listeners` so dashboard action buttons receive immediate reply feedback instead of timing out at 8s.
- Re-enabling the commented-out perception event relay line in `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` (keep current tracked behavior untouched unless explicitly requested).
- Optional authentication middleware for `/api/jane/*` on `:8090` if exposed beyond trusted LAN segments.

---

## Planning Contract

### Key Technical Decisions

- KTD1. **Core three-service bundle without `dotty-pi`** (session-settled: user-approved — chosen over full stack with `dotty-pi` and minimal stack without dashboard: keeps the HA App self-contained without Docker socket access while providing the admin dashboard via HA Ingress). Governs R2.
- KTD2. **GHCR multi-arch base image plus thin local HAOS build** (session-settled: user-directed — chosen over prebuilt full GHCR image and pure local HAOS build: matches the `sweetheart-core` operational workflow with synced `hassio/dotty/app/` and optional startup `repo_url` git pull). Governs R3, R9.
- KTD3. **First-boot model auto-download into `/data/dotty/models/` with per-subdir `/share` override** (session-settled: user-approved — chosen over pre-baking weights in the base image and manual-only provisioning: keeps the base image lean while persisting weights across App upgrades). Governs R6, R7.
- KTD4. **Dual-Python isolation inside the `xiaozhi-esp32-server` base image**: Build `Dockerfile.base` from the pinned multi-arch `ghcr.io/xinnan-tech/xiaozhi-esp32-server@sha256:3accd82a7d1a6c01c58f32f6199400a11655d607780b80219493123dedbb347e` (Debian + Python 3.10.20), keep Xiaozhi on `/usr/local/bin/python`, install `s6-overlay` v3 (`ENTRYPOINT ["/init"]`), and install `uv` + standalone Python 3.12 into `/opt/dotty-venv` for `dotty-behaviour` and `bridge.py`. This preserves Xiaozhi's FunASR/SileroVAD/PyTorch stack with zero dependency conflicts against FastAPI 0.115+ / Pydantic 2.9+. Governs R2, R3.
- KTD5. **Non-blocking model download in `xiaozhi-server` service startup**: Run `fetch_models.sh` inside `s6-rc.d/xiaozhi-server/run` (before `exec python app.py`) rather than inside `01-init`. That allows `dotty-bridge` (`:8081`) and `dotty-behaviour` (`:8090`) to come up immediately on first boot so HA Ingress never returns `502 Bad Gateway` during the 1–3 minute initial download. Governs R7, R10.
- KTD6. **Header-gated `IngressRewriteMiddleware` plus `/ui/perception/feed` SSE proxy in `bridge.py`**: Add a lightweight ASGI middleware to `bridge.py` that activates only when `X-Ingress-Path` is present, validates the prefix against a strict path regex (mirroring `sweetheart-core`), and rewrites HTML/JSON `/ui/` references and `Location`/`HX-Redirect` headers. Add a `/` → `/ui` redirect and proxy `/ui/perception/feed` to `DOTTY_BEHAVIOUR_URL/api/perception/feed` so the dashboard's SSE feed works both standalone and through HA Ingress. Governs R4, R10.
- KTD7. **Explicit port mapping (Ingress-only dashboard default) plus `DOTTY_PUBLIC_HOST` in `ota_handler.py`**: Use explicit `ports:` (`8000/tcp`, `8003/tcp`, `8090/tcp`, and `8081/tcp: null` opt-in only) in `config.yaml` so dashboard access goes through HA Ingress by default (preventing unauthenticated LAN bypass of Ingress auth and `DOTTY_ADMIN_TOKEN`), route inter-service calls over `127.0.0.1` loopback, and honor `DOTTY_PUBLIC_HOST` in `custom-providers/xiaozhi-patches/ota_handler.py` (populated from `host_ip` in `options.json`, falling back to HA Supervisor `GET http://supervisor/network/info` via `hassio_api: true` when blank). Governs R5, R10, R11.
- KTD8. **Symlinked Xiaozhi overrides and preserved asset confinement**: Symlink all custom providers, Xiaozhi patches, `personas/`, `songs/`, `dances.py`, and `data/agent-base-prompt.txt` from `/opt/xiaozhi-esp32-server/...` to `/app/...` so optional `repo_url` live-pulls update Xiaozhi automatically. Copy `dotty-behaviour/assets/` to `/var/lib/dotty-behaviour/assets/` and emit `DOTTY_PLAY_ASSET_ROOTS=/opt/xiaozhi-esp32-server/config/assets:/var/lib/dotty-behaviour/assets:/app/songs` so `http_server.py`'s `os.path.realpath()` confinement accepts both `purr.opus` and symlinked songs. Symlink `models/SenseVoiceSmall`, `models/piper`, and `models/whisper-small.en-ct2` individually so baked-in `models/snakers4_silero-vad` is untouched. Governs R6, R7, R9.
- KTD9. **Quiet defaults for unconfigured background LLM consumers**: In `options_to_config.py`, disable `IDLE_PHOTOGRAPHER_ENABLED` when neither `vision_api_key` nor `openrouter_api_key` is set, and disable `DREAMER_ENABLED` and `DANCE_REFLECTOR_ENABLED` when `narrative_llm_url` is empty, preventing 401/connection-refused log spam on fresh HAOS installs. Governs R5.

### High-Level Technical Design

#### Container Topology & Network Boundaries

```mermaid
flowchart TB
  subgraph LAN["LAN WiFi / Home Assistant"]
    SC["StackChan ESP32-S3"]
    HA["HA Core + Ingress Proxy"]
    SW["Sweetheart Core (:11434) / TTS (:8002)"]
  end

  subgraph Container["HA App Container (s6-overlay v3)"]
    INIT["01-init (oneshot)<br/>options_to_config + git pull + symlinks"]
    XZ["xiaozhi-server (Py 3.10)<br/>:8000 WS · :8003 HTTP/OTA"]
    BH["dotty-behaviour (Py 3.12 venv)<br/>:8090 Perception · Vision · /api/jane"]
    BR["dotty-bridge (Py 3.12 venv)<br/>:8081 Dashboard /ui + Ingress MW"]
    DATA[("/data/dotty/<br/>models · state · logs · secrets · bin")]
    SHARE[("/share/dotty/<br/>optional .config.yaml & model overrides")]
  end

  INIT --> XZ
  INIT --> BH
  INIT --> BR
  SC <-->|"ws://host_ip:8000 · http://host_ip:8003"| XZ
  SC -->|"http://host_ip:8090/api/vision/explain"| BH
  HA -->|"X-Ingress-Path → :8081/ui"| BR
  XZ <-->|"127.0.0.1:8090 / :8003"| BH
  BR -->|"127.0.0.1:8090"| BH
  BR <-->|"127.0.0.1:8003/xiaozhi/admin/*"| XZ
  XZ -->|"OpenAICompat / TTS"| SW
  BH -->|"Narrative LLM"| SW
  XZ -.-> DATA
  BH -.-> DATA
  BR -.-> DATA
  INIT -.-> SHARE
```

#### Startup & Model Provisioning Lifecycle

```mermaid
flowchart TB
  S0["Container Start (/init)"] --> S1["01-init: create /data/dotty/* dirs"]
  S1 --> S2["options_to_config.py<br/>read /data/options.json + Supervisor IP fallback<br/>persist .admin_token & .csrf_secret<br/>write /data/dotty/.env & .config.yaml"]
  S2 --> S3{"repo_url set?"}
  S3 -->|yes| S4["Fail-open git fetch/reset into /app<br/>stamp .bridge-version"]
  S3 -->|no| S5["Keep pre-baked /app"]
  S4 --> S6["Symlink per-subdir models, data/bin, .config.yaml"]
  S5 --> S6
  S6 --> B1["Start dotty-bridge (:8081) immediately"]
  S6 --> B2["Start dotty-behaviour (:8090) immediately"]
  S6 --> X1["xiaozhi-server/run: fetch_models.sh<br/>check /share then /data; atomic .part downloads"]
  X1 --> X2["exec /usr/local/bin/python app.py"]
```

### Output Structure

```text
repository.json
repository.yaml
scripts/
  sync-haos.sh
.github/workflows/
  build-dotty-base.yml
hassio/
  dotty/
    .dockerignore
    CHANGELOG.md
    DOCS.md
    Dockerfile
    Dockerfile.base
    build.yaml
    config.yaml
    icon.png
    app/                        # synced mirror via scripts/sync-haos.sh
    rootfs/
      etc/s6-overlay/s6-rc.d/
        01-init/{type,up}
        xiaozhi-server/{type,dependencies,run}
        dotty-behaviour/{type,dependencies,run}
        dotty-bridge/{type,dependencies,run}
        user/contents.d/{01-init,xiaozhi-server,dotty-behaviour,dotty-bridge}
      usr/bin/
        dotty-init.sh
        options_to_config.py
        fetch_models.sh
tests/
  test_haos_manifests.py
  test_haos_options_to_config.py
  test_haos_ingress.py
  test_ota_public_host.py
  test_sync_haos.py
```

### System-Wide Impact

- **Ruff linting (`pyproject.toml`)**: `ruff check .` scans the entire repo tree; adding `"hassio/dotty/app"` to `tool.ruff.extend-exclude` prevents duplicate lint errors on mirrored files while keeping `hassio/dotty/rootfs/usr/bin/options_to_config.py` linted.
- **Dashboard & CSRF (`bridge.py`, `bridge/dashboard.py`, `bridge/templates/dashboard.html`)**: `IngressRewriteMiddleware` is a strict no-op when `X-Ingress-Path` is absent, preserving standalone Docker behavior. Moving the perception EventSource from `/api/perception/feed` (404 on `:8081`) to `/ui/perception/feed` fixes live perception updates for both HAOS and standalone deployments.
- **OTA handler (`custom-providers/xiaozhi-patches/ota_handler.py`)**: Reading `DOTTY_PUBLIC_HOST` before calling `get_local_ip()` is backward-compatible when unset.
- **CI workflows (`.github/workflows/ci.yml`)**: Existing `yaml-lint` and `python-tests` jobs will automatically validate the new YAML files and tests under `tests/`.

### Risks & Dependencies

- **HAOS host RAM**: Running `SenseVoiceSmall` + `SileroVAD` + `LocalPiper` + 3 Python daemons in one container requires at least 4 GB RAM (`custom-providers/asr/fun_local.py` warns below 2 GB). Document this hardware minimum in `hassio/dotty/DOCS.md`.
- **Base image digest & s6-overlay arch mapping**: `Dockerfile.base` must map `TARGETARCH` (`amd64` → `x86_64`, `arm64` → `aarch64`) when downloading `s6-overlay` tarballs. Verified that `ghcr.io/xinnan-tech/xiaozhi-esp32-server@sha256:3accd82a7d1a6c01c58f32f6199400a11655d607780b80219493123dedbb347e` publishes both `linux/amd64` and `linux/arm64` manifests.
- **Mirror drift**: Changes to `bridge.py`, `dotty-behaviour/`, or `custom-providers/` must be synced into `hassio/dotty/app/` via `scripts/sync-haos.sh`; `test_sync_haos.py` enforces parity in `pytest`.
- **Two `receiveAudioHandle.py` copies in repo**: Both root `receiveAudioHandle.py` and `custom-providers/xiaozhi-patches/receiveAudioHandle.py` exist; mirror `custom-providers/xiaozhi-patches/receiveAudioHandle.py` (matching active `docker-compose.yml`) and always export `DOTTY_KID_MODE_STATE` / `DOTTY_SMART_MODE_STATE` pointing to `/data/dotty/state/`.
- **Commented-out perception relay**: `custom-providers/xiaozhi-patches/textMessageHandlerRegistry.py` currently has the perception event POST spawn commented out; document this operational caveat in `hassio/dotty/DOCS.md` rather than silently altering tracked upstream/local patch behavior.

### Sources & Research

- Sibling HA App reference patterns: `sweetheart-core` (`repository.json`, `repository.yaml`, `hassio/sweetheart/{config.yaml,build.yaml,Dockerfile,Dockerfile.base}`, `.github/workflows/build-base-image.yml`, `hassio/sweetheart/rootfs/usr/bin/{sweetheart-init.sh,options_to_env.py}`, `src/dashboard/routers/{avatar.py,grafana.py}`).
- Local runtime & mount wiring: `Dockerfile`, `docker-compose.yml`, `compose.all-in-one.yml`, `bridge/Dockerfile`, `bridge/docker-compose.yml`, `dotty-behaviour/Dockerfile`, `dotty-behaviour/docker-compose.yml`, `data/.config.yaml`, `.config.yaml.template`.
- Model download URLs and size floors: `Makefile` (`fetch-models` target).
- Dashboard, CSRF, and OTA integration seams: `bridge.py`, `bridge/csrf.py`, `bridge/dashboard.py`, `bridge/templates/dashboard.html`, `dotty-behaviour/config.py`, `dotty-behaviour/routes/perception.py`, `custom-providers/xiaozhi-patches/{http_server.py,ota_handler.py,textMessageHandlerRegistry.py}`.

---

## Implementation Units

### U1. Repository Metadata, Mirror Sync Script & Lint Exclusion

- **Goal:** Establish the Home Assistant App repository root files, the deterministic `hassio/dotty/app/` mirror sync script (with `--check` parity mode), `ruff` exclusion for the mirrored directory, and App documentation/changelog/icon scaffolding.
- **Requirements:** R1, R3, R4
- **Dependencies:** None
- **Files:**
  - Create: `repository.json`
  - Create: `repository.yaml`
  - Create: `scripts/sync-haos.sh`
  - Create: `hassio/dotty/.dockerignore`
  - Create: `hassio/dotty/CHANGELOG.md`
  - Create: `hassio/dotty/DOCS.md`
  - Create: `hassio/dotty/icon.png`
  - Modify: `pyproject.toml`
  - Test: `tests/test_sync_haos.py`
- **Approach:**
  1. Add `repository.json` and `repository.yaml` at repo root pointing to `https://github.com/jcdietrich/dotty-stackchan` per R1.
  2. Create `scripts/sync-haos.sh` to copy the exact runtime subset (`bridge.py`, `bridge/` excluding tests/caches, `dotty-behaviour/` keeping its `logs/` Python package and excluding only `.venv`, `tests`, `__pycache__`, `.pytest_cache`, `*.pyc`, `custom-providers/` excluding `pi_voice/tests`, `personas/`, `songs/`, `dances.py`, `data/agent-base-prompt.txt`, `household.example.yaml`) into `hassio/dotty/app/` cleanly with `rsync --delete` (or portable `tar`/Python fallback), plus a `--check` flag that exits non-zero on drift.
  3. Add `"hassio/dotty/app"` to `tool.ruff.extend-exclude` in `pyproject.toml`.
  4. Author `hassio/dotty/DOCS.md` covering HA App Store installation, option reference, StackChan OTA URL setup, `/share/dotty/` overrides, 4 GB RAM recommendation, trusted-LAN-only warning for ports `8000`/`8003`/`8090`, and the `textMessageHandlerRegistry.py` perception-relay note.
  5. Copy `bridge/static/icon-192.png` (or `bridge/assets/apple-touch-icon.png`) to `hassio/dotty/icon.png`.
- **Patterns to follow:** `sweetheart-core` `repository.json` / `repository.yaml` / `hassio/sweetheart/DOCS.md`; existing shell scripts in `scripts/`.
- **Test scenarios:**
  - `repository.json` and `repository.yaml` parse cleanly and match on `name`, `url`, and `maintainer`.
  - `scripts/sync-haos.sh --check` passes after sync and fails with a clear diff when a mirrored file is modified or missing.
  - `scripts/sync-haos.sh` excludes `__pycache__`, `.venv`, `tests/`, and `.env` secrets from `hassio/dotty/app/`.
- **Verification:** `pytest tests/test_sync_haos.py` passes and `ruff check .` stays green with zero warnings on mirrored files.

### U2. HA App Manifest, Multi-Arch Base Image & GHCR Workflow

- **Goal:** Define the Home Assistant App manifest (`config.yaml`, `build.yaml`), multi-arch `Dockerfile.base` (Xiaozhi Python 3.10 + `s6-overlay` v3 + `uv` Python 3.12 `/opt/dotty-venv`), thin HAOS `Dockerfile`, and GitHub Actions workflow to publish `ghcr.io/jcdietrich/dotty-base:{arch}`.
- **Requirements:** R2, R3, R5, R10, R11
- **Dependencies:** U1
- **Files:**
  - Create: `hassio/dotty/config.yaml`
  - Create: `hassio/dotty/build.yaml`
  - Create: `hassio/dotty/Dockerfile.base`
  - Create: `hassio/dotty/Dockerfile`
  - Create: `.github/workflows/build-dotty-base.yml`
  - Test: `tests/test_haos_manifests.py`
- **Approach:**
  1. Write `hassio/dotty/config.yaml` with `slug: dotty`, `arch: [aarch64, amd64]`, `startup: services`, `boot: auto`, `init: false`, `hassio_api: true`, `hassio_role: default`, `ingress: true`, `ingress_port: 8081`, `ingress_entry: /ui`, `panel_icon: mdi:robot-happy`, `panel_title: Dotty`, `map: [share:ro]`, explicit `ports` (`8000/tcp: 8000`, `8003/tcp: 8003`, `8081/tcp: null`, `8090/tcp: 8090`), and typed `options` + `schema` covering all R5 settings (using `password?` for `admin_token`, `llm_api_key`, `vision_api_key`, and `openrouter_api_key`).
  2. Write `hassio/dotty/build.yaml` mapping `aarch64` and `amd64` to `ghcr.io/jcdietrich/dotty-base:{arch}` per KTD2.
  3. Write `hassio/dotty/Dockerfile.base` per KTD4: start from the pinned `xiaozhi-esp32-server` digest, install Xiaozhi extras (`piper-tts`, `scipy`, `numpy`, `mido`, `faster-whisper`) and apt packages (`fluidsynth`, `fluid-soundfont-gm`, `curl`, `git`, `jq`, `xz-utils`, `ca-certificates`), install `s6-overlay` v3 (`noarch` + arch-mapped binary) with `ENTRYPOINT ["/init"]`, install `uv` + standalone Python 3.12, and build `/opt/dotty-venv` from `bridge/requirements.txt` and `dotty-behaviour/requirements.txt`.
  4. Write `hassio/dotty/Dockerfile` per KTD8: `COPY app /app`, copy `dotty-behaviour/assets` to `/var/lib/dotty-behaviour/assets`, create symlinks from `/opt/xiaozhi-esp32-server/...` to `/app/...` for all custom providers (including `/opt/xiaozhi-esp32-server/core/utils/textUtils.py` → `/app/custom-providers/textUtils.py`), Xiaozhi patches (including `openai_compat_tts.py`, `connection.py`, `receiveAudioHandle.py`, `ota_handler.py`, `http_server.py`, `websocket_server.py`, `portal_bridge.py`, `textMessageHandlerRegistry.py`), `personas/`, `songs/`, `dances.py`, and `/opt/xiaozhi-esp32-server/agent-base-prompt.txt` → `/app/data/agent-base-prompt.txt`, `COPY rootfs /`, and `chmod +x` init/s6 scripts.
  5. Add `.github/workflows/build-dotty-base.yml` mirroring `sweetheart-core`'s `build-base-image.yml` (matrix over `amd64` and `aarch64` using QEMU + Buildx, pushing `ghcr.io/jcdietrich/dotty-base:{arch}`).
- **Execution note:** This unit is primarily packaging and manifest configuration; validate YAML schemas and Dockerfile structure with unit tests, and run a local Docker build smoke check when Docker is available.
- **Patterns to follow:** `Dockerfile`, `bridge/Dockerfile`, `dotty-behaviour/Dockerfile`, and `sweetheart-core`'s `hassio/sweetheart/{config.yaml,build.yaml,Dockerfile,Dockerfile.base}` and `.github/workflows/build-base-image.yml`.
- **Test scenarios:**
  - `hassio/dotty/config.yaml` parses as valid YAML, declares `ingress: true`, `ingress_port: 8081`, `ingress_entry: /ui`, `init: false`, `hassio_api: true`, `map: [share:ro]`, `8081/tcp: null`, `arch: [aarch64, amd64]`, uses `password?` for secret options, and every key in `options` has a matching entry in `schema`.
  - `hassio/dotty/build.yaml` declares `build_from` entries for every architecture listed in `config.yaml`.
  - `.github/workflows/build-dotty-base.yml` parses as valid YAML and targets both `amd64` and `aarch64`.
- **Verification:** `pytest tests/test_haos_manifests.py` passes and YAML lint passes on all new manifests and workflow files.

### U3. Options-to-Config Translator & Model Provisioner

- **Goal:** Build `options_to_config.py` (translating `/data/options.json` into `/data/dotty/.env` and `/data/dotty/.config.yaml` with secret persistence, LAN IP resolution, and `/share` override handling) and `fetch_models.sh` (idempotent atomic model downloader with per-subdir `/share` layering).
- **Requirements:** R5, R6, R7, R8, R11, R12
- **Dependencies:** U2
- **Files:**
  - Create: `hassio/dotty/rootfs/usr/bin/options_to_config.py`
  - Create: `hassio/dotty/rootfs/usr/bin/fetch_models.sh`
  - Test: `tests/test_haos_options_to_config.py`
- **Approach:**
  1. Implement `options_to_config.py` using only Python stdlib + `PyYAML` (runnable via `/opt/dotty-venv/bin/python3`):
     - Read `/data/options.json` (gracefully defaulting if absent).
     - Resolve `TZ` (options → `/run/s6/container_environment/TZ` → env → `America/Toronto`) and compute numeric `timezone_offset` via `zoneinfo.ZoneInfo`.
     - Resolve `host_ip` (options → HA Supervisor `GET http://supervisor/network/info` using `SUPERVISOR_TOKEN` from env or `/run/s6/container_environment/SUPERVISOR_TOKEN` → fallback `127.0.0.1` with warning).
     - Persist generated `DOTTY_ADMIN_TOKEN` (when unset in options) in `/data/dotty/secrets/.admin_token` and `DOTTY_CSRF_SECRET` in `/data/dotty/secrets/.csrf_secret` (mode `0600`) per R12.
     - Emit `/data/dotty/.env` atomically with mode `0600`, applying `shlex.quote()` and rejecting `\r`/`\n` on all values, containing shared persistent paths (`/data/dotty/{state,logs,secrets}`), `DOTTY_PLAY_ASSET_ROOTS=/opt/xiaozhi-esp32-server/config/assets:/var/lib/dotty-behaviour/assets:/app/songs`, loopback inter-service URLs (`XIAOZHI_HOST=127.0.0.1`, `VISION_BRIDGE_URL=http://127.0.0.1:8090`, `DOTTY_BEHAVIOUR_URL=http://127.0.0.1:8090`), `DOTTY_PUBLIC_HOST`, `DOTTY_REPO_URL`, `DOTTY_ASR_MODULE`, `DOTTY_TTS_MODULE`, `DOTTY_PIPER_VOICE` (validated `<lang>_<REGION>-<name>-<quality>` format), LLM/narrative/vision settings, KTD9 quiet defaults for unconfigured VLM/narrative consumers, and optional `/data/dotty/.env.extra` append.
     - Render `/data/dotty/.config.yaml` atomically with mode `0600` (`selected_module.LLM: OpenAICompat`, configured ASR/TTS/LLM blocks, `server.websocket` / `server.vision_explain` using `host_ip`, and `LocalPiper` paths under `/opt/xiaozhi-esp32-server/models/piper/`). If `/share/dotty/.config.yaml` exists, validate it with `yaml.safe_load()` and `isinstance(data, dict)`, warn loudly, and copy it with mode `0600` (falling back to generated config if invalid).
  2. Implement `fetch_models.sh` reading `DOTTY_ASR_MODULE`, `DOTTY_TTS_MODULE`, and `DOTTY_PIPER_VOICE` from `/data/dotty/.env`, using the HuggingFace URLs and stub-guard size floors from `Makefile` (`SenseVoiceSmall` `model.pt > 209715200` bytes, `> 100` bytes for small files, `.onnx > 1048576` bytes, `.onnx.json` valid JSON via `jq`), deriving Piper multi-voice URLs from `<lang>/<lang>_<REGION>/<name>/<quality>/<voice>.onnx{,.json}` (matching `scripts/voice-catalog.txt`), downloading to `.part` files and atomically moving into `/data/dotty/models/<subdir>/`. Skip any subdir already populated in `/share/dotty/models/<subdir>` or `/data/dotty/models/<subdir>`. Download only the selected ASR model (`FunASR` or `WhisperLocal`) plus the selected `LocalPiper` voice (when `DOTTY_TTS_MODULE == LocalPiper`).
- **Patterns to follow:** `sweetheart-core`'s `hassio/sweetheart/rootfs/usr/bin/options_to_env.py`; `Makefile` `fetch-models` target; `data/.config.yaml`.
- **Test scenarios:**
  - **Happy path:** Default options produce valid `.env` and `.config.yaml` with `LLM: OpenAICompat`, `ASR: FunASR`, `TTS: LocalPiper`, loopback inter-service URLs, and `/data/dotty/*` paths.
  - **TTS/ASR variants:** Selecting `OpenaiCompatTTS` or `WhisperLocal` renders the matching `selected_module` and provider config blocks.
  - **Secret persistence:** First run generates `.admin_token` and `.csrf_secret`; second run reuses the exact same persisted values; explicit `admin_token` in options overrides the generated file.
  - **LAN IP fallback:** Empty `host_ip` queries mocked Supervisor network API and populates `DOTTY_PUBLIC_HOST`, `server.websocket`, and `server.vision_explain`; unreachable Supervisor falls back gracefully without crashing.
  - **Overrides & security error handling:** Valid `/share/dotty/.config.yaml` overrides generated YAML and logs a warning; malformed YAML or `!!python/object` tags in `/share/dotty/.config.yaml` are rejected safely via `yaml.safe_load()` and fall back to generated YAML; shell metacharacters (`$(id)`, `` `id` ``) in options are safely quoted via `shlex.quote()` in `.env`; `/data/dotty/.env` and `/data/dotty/.config.yaml` are written with mode `0600`; `/data/dotty/.env.extra` lines append cleanly.
  - **Quiet consumer defaults (KTD9):** Empty `vision_api_key`/`openrouter_api_key` sets `IDLE_PHOTOGRAPHER_ENABLED=0`; empty `narrative_llm_url` sets `DREAMER_ENABLED=0` and `DANCE_REFLECTOR_ENABLED=0`.
- **Verification:** `pytest tests/test_haos_options_to_config.py` passes with 100% pass rate on all scenarios.

### U4. s6-overlay Init & Multi-Service Supervision

- **Goal:** Wire the `s6-overlay` v3 service definitions (`01-init`, `xiaozhi-server`, `dotty-behaviour`, `dotty-bridge`) and `dotty-init.sh` bootstrap script so all three services start cleanly, share persistent `/data/dotty/` state, and support fail-open `repo_url` live-pulls.
- **Requirements:** R2, R6, R7, R8, R9, R12
- **Dependencies:** U2, U3
- **Files:**
  - Create: `hassio/dotty/rootfs/usr/bin/dotty-init.sh`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/01-init/type`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/01-init/up`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/xiaozhi-server/type`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/xiaozhi-server/dependencies`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/xiaozhi-server/run`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-behaviour/type`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-behaviour/dependencies`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-behaviour/run`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-bridge/type`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-bridge/dependencies`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/dotty-bridge/run`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/user/contents.d/01-init`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/user/contents.d/xiaozhi-server`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/user/contents.d/dotty-behaviour`
  - Create: `hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/user/contents.d/dotty-bridge`
  - Test: `tests/test_haos_manifests.py` (extend to verify s6 service tree & script syntax)
- **Approach:**
  1. Write `dotty-init.sh`:
     - Create `/data/dotty/{models/SenseVoiceSmall,models/piper,models/whisper-small.en-ct2,state,logs,secrets,bin,tmp}`.
     - Run `/opt/dotty-venv/bin/python3 /usr/bin/options_to_config.py` and source `/data/dotty/.env`.
     - Configure container timezone from `TZ`.
     - If `DOTTY_REPO_URL` is non-empty, run `GIT_TERMINAL_PROMPT=0 timeout 30s git fetch --depth 1 "$DOTTY_REPO_URL" HEAD` and `git reset --hard FETCH_HEAD` into `/app` without persisting credentials in `/app/.git/config`, with credential-masked logging and fail-open fallback to pre-baked `/app` on any error; stamp `/app/.bridge-version` with the short git SHA.
     - Symlink `/opt/xiaozhi-esp32-server/data/.config.yaml` → `/data/dotty/.config.yaml`, `data/bin` → `/data/dotty/bin`, `tmp` → `/data/dotty/tmp`, and each model subdir (`SenseVoiceSmall`, `piper`, `whisper-small.en-ct2`) individually to `/share/dotty/models/<sub>` if non-empty else `/data/dotty/models/<sub>`, preserving baked-in `models/snakers4_silero-vad` per KTD8.
     - Seed `/data/dotty/state/household.yaml` from `/app/household.example.yaml` if absent.
  2. Configure `01-init` (`oneshot`, invoking `/command/with-contenv /usr/bin/dotty-init.sh` so `SUPERVISOR_TOKEN` is exposed under s6-overlay v3) and the three `longrun` services (`#!/command/with-contenv bash`, all depending on `01-init`):
     - `dotty-bridge/run`: source `/data/dotty/.env`, `cd /app`, `exec /opt/dotty-venv/bin/python3 bridge.py`.
     - `dotty-behaviour/run`: source `/data/dotty/.env`, `cd /app/dotty-behaviour`, `exec /opt/dotty-venv/bin/python3 -m uvicorn main:app --host 0.0.0.0 --port 8090 --log-level info`.
     - `xiaozhi-server/run`: source `/data/dotty/.env`, invoke `/usr/bin/fetch_models.sh` (per KTD5 so `:8081` Ingress is already live), `cd /opt/xiaozhi-esp32-server`, `exec /usr/local/bin/python app.py`.
- **Execution note:** Prefer `bash -n` syntax verification plus s6 directory-structure assertions in `tests/test_haos_manifests.py`, followed by a container boot smoke test if Docker is available.
- **Patterns to follow:** `sweetheart-core`'s `hassio/sweetheart/rootfs/usr/bin/sweetheart-init.sh` and `hassio/sweetheart/rootfs/etc/s6-overlay/s6-rc.d/`.
- **Test scenarios:**
  - Every service in `user/contents.d/` has a matching `s6-rc.d/<service>/type` and `run` (or `up`) file, and all three longrun services declare `01-init` in `dependencies`.
  - `bash -n` passes on `dotty-init.sh`, `fetch_models.sh`, and all s6 `run` scripts.
  - `dotty-init.sh` masks credentials in `DOTTY_REPO_URL` before printing (verified via regex/helper test).
- **Verification:** `pytest tests/test_haos_manifests.py` passes and `bash -n` exits 0 on all shell scripts.

### U5. Dashboard HA Ingress Middleware, Perception Feed Proxy & OTA Public Host

- **Goal:** Make `bridge.py` and `bridge/dashboard.py` work seamlessly behind Home Assistant Ingress (without changing standalone behavior), fix the broken `/api/perception/feed` SSE URL via a `/ui/perception/feed` proxy, and add `DOTTY_PUBLIC_HOST` support to `ota_handler.py`.
- **Requirements:** R4, R10, R11
- **Dependencies:** None
- **Files:**
  - Modify: `bridge.py`
  - Modify: `bridge/dashboard.py`
  - Modify: `bridge/requirements.txt`
  - Modify: `bridge/templates/dashboard.html`
  - Modify: `custom-providers/xiaozhi-patches/ota_handler.py`
  - Test: `tests/test_haos_ingress.py`
  - Test: `tests/test_ota_public_host.py`
- **Approach:**
  1. In `bridge.py`, add a `GET /` redirect to `/ui` (respecting `X-Ingress-Path` when present) and register `IngressRewriteMiddleware` per KTD6:
     - When `X-Ingress-Path` is absent, fails strict segment validation (`^(/[A-Za-z0-9_-]+)+$`, rejecting leading/repeated slashes such as `//evil-host`), or comes from an untrusted peer when `DOTTY_TRUSTED_INGRESS_PROXY` is set (default `172.30.32.2` in HAOS `.env`), pass through untouched.
     - When valid, rewrite `Location` and `HX-Redirect` headers starting with `/ui` to `<prefix>/ui`, and for `text/html`, `application/json` (for `manifest.json`, matching both `"/ui"` and `"/ui/`), and `application/javascript` responses (never streaming `text/event-stream`), prefix root-relative `/ui` occurrences (`href="/ui`, `src="/ui`, `action="/ui`, `hx-get="/ui`, `hx-post="/ui`, `hx-delete="/ui`, `'/ui/`, `"/ui(?=/|")`) with `<prefix>` and update `Content-Length`.
  2. Add `httpx>=0.27,<1` to `bridge/requirements.txt`, add `GET /ui/perception/feed` in `bridge/dashboard.py` as an async streaming SSE proxy to `{DOTTY_BEHAVIOUR_URL}/api/perception/feed` (handling upstream disconnect gracefully), and update `bridge/templates/dashboard.html` to connect `EventSource('/ui/perception/feed')` instead of `EventSource('/api/perception/feed')`.
  3. In `custom-providers/xiaozhi-patches/ota_handler.py`, read `os.environ.get("DOTTY_PUBLIC_HOST", "").strip()` and prefer it over `get_local_ip()` when composing `firmware.url` and fallback `websocket.url` per KTD7.
- **Patterns to follow:** `sweetheart-core`'s `src/dashboard/routers/{avatar.py,grafana.py}` ingress prefix validation and HTML/Location rewriting; existing `bridge/csrf.py` ASGI middleware and `tests/test_dashboard_csrf.py` / `tests/test_bridge_routes.py`.
- **Test scenarios:**
  - **Happy path (Ingress):** `GET /ui` with `X-Ingress-Path: /api/hassio_ingress/abc123` returns 200 HTML with `/api/hassio_ingress/abc123/ui/static/htmx.min.js`, `hx-get="/api/hassio_ingress/abc123/ui/..."`, and `EventSource('/api/hassio_ingress/abc123/ui/perception/feed')`.
  - **Standalone parity:** `GET /ui` without `X-Ingress-Path` returns unmodified `/ui/...` paths and `GET /` redirects to `/ui`.
  - **Security / edge cases:** Malicious `X-Ingress-Path` (e.g., `//evil.com`, `//evil-host`, `///evil`, or containing quotes/newlines) is rejected and treated as empty; untrusted client IPs are ignored when `DOTTY_TRUSTED_INGRESS_PROXY` is set; `text/event-stream` responses are not buffered or rewritten; `GET /ui/manifest.json` rewrites `start_url` (`"/ui"`), `scope` (`"/ui"`), and icon `src` under Ingress.
  - **CSRF integration:** `POST /ui/actions/*` with valid `dotty_csrf` cookie + `X-CSRF-Token` header succeeds with `X-Ingress-Path` present.
  - **OTA public host:** With `DOTTY_PUBLIC_HOST=192.168.86.199`, `ota_handler.py` composes `http://192.168.86.199:8003/xiaozhi/ota/download/...`; when unset, falls back to `get_local_ip()`.
- **Verification:** `pytest tests/test_haos_ingress.py tests/test_ota_public_host.py tests/test_dashboard_csrf.py tests/test_bridge_routes.py` all pass.

### U6. Sync Mirror & Full Verification Pass

- **Goal:** Populate `hassio/dotty/app/` with the finalized runtime files (including U5's Ingress and OTA changes) and verify full repo test, lint, and parity gates.
- **Requirements:** R1, R3, R4, R10, R11
- **Dependencies:** U1, U2, U3, U4, U5
- **Files:**
  - Update: `hassio/dotty/app/` (generated via `scripts/sync-haos.sh`)
- **Approach:**
  1. Run `scripts/sync-haos.sh` to populate `hassio/dotty/app/` from the updated working tree.
  2. Verify `scripts/sync-haos.sh --check` exits 0 and confirm no `.env`, `__pycache__`, or secret files exist under `hassio/dotty/app/`.
  3. Run the full Verification Contract gates (`ruff check .`, both `pytest` suites, and YAML validation).
- **Test scenarios:** Test expectation: none -- verification unit executing the existing and newly added suites from U1–U5 plus mirror parity check.
- **Verification:** All Verification Contract commands pass with zero regressions.

---

## Verification Contract

| Gate | Command | Scope | Pass Signal |
|---|---|---|---|
| Python lint | `ruff check .` | Whole repo (excluding `hassio/dotty/app`) | Exit 0, zero errors |
| Root & HAOS unit tests | `pytest tests/ custom-providers/pi_voice/tests/ -v --tb=short --cov --cov-report=` | `bridge.py`, Ingress, OTA, manifests, `options_to_config.py`, sync script | All tests pass |
| Behaviour unit tests | `pytest dotty-behaviour/tests/ -v --tb=short --cov --cov-append --cov-report=term --cov-fail-under=56` | `dotty-behaviour` daemon | All tests pass, coverage >= 56% |
| Mirror parity | `scripts/sync-haos.sh --check` | `hassio/dotty/app/` vs repo root | Exit 0, zero drift |
| Shell syntax | `bash -n scripts/sync-haos.sh hassio/dotty/rootfs/usr/bin/*.sh hassio/dotty/rootfs/etc/s6-overlay/s6-rc.d/*/run` | All HAOS bash scripts | Exit 0 |
| YAML validation | `python3 -c "import yaml, glob; [yaml.safe_load(open(f)) for f in ['repository.yaml', 'hassio/dotty/config.yaml', 'hassio/dotty/build.yaml', '.github/workflows/build-dotty-base.yml']]"` | New HAOS & GHA YAML files | Exit 0 |

---

## Definition of Done

- All six Implementation Units (`U1`–`U6`) are implemented and satisfy requirements `R1`–`R12`.
- All Verification Contract commands pass cleanly on the final tree.
- `hassio/dotty/app/` is synced with zero drift (`scripts/sync-haos.sh --check` exits 0) and contains no secrets, `.env` files, or test/cache artifacts.
- Standalone Docker Compose files remain unmodified and functional.
- Any temporary, experimental, or abandoned-attempt files created during implementation are removed before completion.
- All commits authored with AI assistance preserve `Co-Authored-By:` trailers per `AI_TRANSPARENCY.md`.
