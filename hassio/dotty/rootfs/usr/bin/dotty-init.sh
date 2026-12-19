#!/usr/bin/env bash
# s6-overlay oneshot init script for Dotty StackChan on HAOS.
set -euo pipefail

echo "=== Dotty StackChan HAOS App Initializing ==="

DATA_DIR="${DOTTY_DATA_DIR:-/data/dotty}"
SHARE_DIR="${DOTTY_SHARE_DIR:-/share/dotty}"

mkdir -p \
    "$DATA_DIR/models/SenseVoiceSmall" \
    "$DATA_DIR/models/piper" \
    "$DATA_DIR/models/whisper-small.en-ct2" \
    "$DATA_DIR/state" \
    "$DATA_DIR/logs" \
    "$DATA_DIR/secrets" \
    "$DATA_DIR/bin" \
    "$DATA_DIR/tmp" \
    /app

# Translate /data/options.json -> /data/dotty/.env and /data/dotty/.config.yaml
/opt/dotty-venv/bin/python3 /usr/bin/options_to_config.py

set -a
[ -f "$DATA_DIR/.env" ] && . "$DATA_DIR/.env"
set +a

# Configure container system timezone
if [ -n "${TZ:-}" ] && [ -f "/usr/share/zoneinfo/${TZ}" ]; then
    ln -snf "/usr/share/zoneinfo/${TZ}" /etc/localtime 2>/dev/null || true
    echo "${TZ}" > /etc/timezone 2>/dev/null || true
fi

sanitize_url() {
    echo "$1" | sed -E 's#(://[^:]+:)[^@]+@#\1<TOKEN>@#; s#(://)[^:@]+@#\1<TOKEN>@#'
}

# Optional fail-open live git sync into /app without persisting credentials in .git/config
export GIT_TERMINAL_PROMPT=0
if [ -n "${DOTTY_REPO_URL:-}" ]; then
    SAFE_URL="$(sanitize_url "$DOTTY_REPO_URL")"
    echo "Syncing Dotty codebase from ${SAFE_URL}..."
    git config --global --add safe.directory /app 2>/dev/null || true
    if [ ! -d "/app/.git" ]; then
        git -C /app init -q 2>/dev/null || true
    fi
    if timeout 30s git -C /app fetch --depth 1 "$DOTTY_REPO_URL" HEAD >/dev/null 2>&1 \
        && git -C /app reset --hard FETCH_HEAD >/dev/null 2>&1; then
        git -C /app rev-parse --short HEAD > /app/.bridge-version 2>/dev/null || true
        echo "Updated /app to $(cat /app/.bridge-version 2>/dev/null || echo unknown)."
    else
        echo "WARNING: Failed to fetch ${SAFE_URL}; continuing with pre-baked /app code."
    fi
fi

# Seed default household.yaml if absent
if [ ! -f "$DATA_DIR/state/household.yaml" ] && [ -f /app/household.example.yaml ]; then
    cp /app/household.example.yaml "$DATA_DIR/state/household.yaml"
fi

# Symlink Xiaozhi config, OTA bin, tmp, and per-subdir models (preserving baked-in snakers4_silero-vad)
mkdir -p /opt/xiaozhi-esp32-server/data /opt/xiaozhi-esp32-server/models /opt/xiaozhi-esp32-server/core/utils /opt/xiaozhi-esp32-server/core/providers/asr
[ -f /app/custom-providers/xiaozhi-patches/device_command.py ] && ln -sfn /app/custom-providers/xiaozhi-patches/device_command.py /opt/xiaozhi-esp32-server/core/utils/device_command.py
[ -f /app/custom-providers/asr/sensevoice_onnx.py ] && ln -sfn /app/custom-providers/asr/sensevoice_onnx.py /opt/xiaozhi-esp32-server/core/providers/asr/sensevoice_onnx.py
[ -f /app/custom-providers/asr/wyoming_asr.py ] && ln -sfn /app/custom-providers/asr/wyoming_asr.py /opt/xiaozhi-esp32-server/core/providers/asr/wyoming_asr.py
ln -sfn "$DATA_DIR/.config.yaml" /opt/xiaozhi-esp32-server/data/.config.yaml
rm -rf /opt/xiaozhi-esp32-server/data/bin /opt/xiaozhi-esp32-server/tmp
ln -sfn "$DATA_DIR/bin" /opt/xiaozhi-esp32-server/data/bin
ln -sfn "$DATA_DIR/tmp" /opt/xiaozhi-esp32-server/tmp

for sub in SenseVoiceSmall piper whisper-small.en-ct2; do
    rm -rf "/opt/xiaozhi-esp32-server/models/${sub}"
    if [ -d "$SHARE_DIR/models/${sub}" ] && [ -n "$(ls -A "$SHARE_DIR/models/${sub}" 2>/dev/null || true)" ]; then
        echo "Using /share override for models/${sub}"
        ln -sfn "$SHARE_DIR/models/${sub}" "/opt/xiaozhi-esp32-server/models/${sub}"
    else
        ln -sfn "$DATA_DIR/models/${sub}" "/opt/xiaozhi-esp32-server/models/${sub}"
    fi
done

echo "=== Dotty StackChan Initialization Complete ==="
