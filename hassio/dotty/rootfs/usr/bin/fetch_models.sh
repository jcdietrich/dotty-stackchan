#!/usr/bin/env bash
# First-boot / idempotent ASR & TTS model provisioner for Dotty HAOS App.
# Downloads missing weights atomically (.part -> mv) with stub-guard size floors
# into /data/dotty/models/<subdir>/ unless already present in /share/dotty/models/<subdir>/.
set -euo pipefail

DATA_MODELS="${DOTTY_MODELS_DIR:-/data/dotty/models}"
SHARE_MODELS="${DOTTY_SHARE_MODELS_DIR:-/share/dotty/models}"
ASR_MODULE="${DOTTY_ASR_MODULE:-FunASR}"
TTS_MODULE="${DOTTY_TTS_MODULE:-LocalPiper}"
PIPER_VOICE="${DOTTY_PIPER_VOICE:-en_US-bobby-medium}"

dl_atomic() {
    local url="$1"
    local dest="$2"
    local min_bytes="$3"
    local part="${dest}.part"

    mkdir -p "$(dirname "$dest")"
    rm -f "$part"
    echo "Downloading $(basename "$dest") ..."
    curl -fL --retry 3 --retry-delay 1 "$url" -o "$part"
    local size
    size="$(wc -c < "$part" | tr -d ' ')"
    if [ "$size" -lt "$min_bytes" ]; then
        rm -f "$part"
        echo "ERROR: Downloaded $(basename "$dest") too small (${size} < ${min_bytes} bytes)." >&2
        return 1
    fi
    mv -f "$part" "$dest"
}

dir_has_files() {
    [ -d "$1" ] && [ -n "$(ls -A "$1" 2>/dev/null || true)" ]
}

provision_sensevoice() {
    local share_dir="$SHARE_MODELS/SenseVoiceSmall"
    local dest_dir="$DATA_MODELS/SenseVoiceSmall"
    if dir_has_files "$share_dir"; then
        echo "SenseVoiceSmall: using override in $share_dir"
        return 0
    fi
    local repo="https://huggingface.co/FunAudioLLM/SenseVoiceSmall/resolve/main"
    local files="model.pt config.yaml configuration.json am.mvn chn_jpn_yue_eng_ko_spectok.bpe.model"
    for f in $files; do
        local min_bytes=100
        [ "$f" = "model.pt" ] && min_bytes=209715200
        if [ -f "$dest_dir/$f" ] && [ "$(wc -c < "$dest_dir/$f" | tr -d ' ')" -ge "$min_bytes" ]; then
            continue
        fi
        dl_atomic "$repo/$f" "$dest_dir/$f" "$min_bytes"
    done
    echo "SenseVoiceSmall ready."
}

provision_whisper() {
    local share_dir="$SHARE_MODELS/whisper-small.en-ct2"
    local dest_dir="$DATA_MODELS/whisper-small.en-ct2"
    if dir_has_files "$share_dir"; then
        echo "WhisperLocal: using override in $share_dir"
        return 0
    fi
    local repo="https://huggingface.co/Systran/faster-whisper-small.en/resolve/main"
    local files="config.json model.bin tokenizer.json vocabulary.txt"
    for f in $files; do
        local min_bytes=100
        [ "$f" = "model.bin" ] && min_bytes=104857600
        if [ -f "$dest_dir/$f" ] && [ "$(wc -c < "$dest_dir/$f" | tr -d ' ')" -ge "$min_bytes" ]; then
            continue
        fi
        dl_atomic "$repo/$f" "$dest_dir/$f" "$min_bytes"
    done
    echo "WhisperLocal ready."
}

provision_piper() {
    local share_dir="$SHARE_MODELS/piper"
    local dest_dir="$DATA_MODELS/piper"
    local onnx="${PIPER_VOICE}.onnx"
    local cfg="${PIPER_VOICE}.onnx.json"

    if [ -f "$share_dir/$onnx" ] && [ -f "$share_dir/$cfg" ]; then
        echo "Piper ($PIPER_VOICE): using override in $share_dir"
        return 0
    fi

    # Derive HF path from <lang>_<REGION>-<name>-<quality>
    local locale="${PIPER_VOICE%%-*}"
    local rest="${PIPER_VOICE#*-}"
    local quality="${rest##*-}"
    local name="${rest%-*}"
    local lang="${locale%%_*}"
    local base="https://huggingface.co/rhasspy/piper-voices/resolve/main/${lang}/${locale}/${name}/${quality}"
    local release_base="${DOTTY_PIPER_RELEASE_URL:-https://github.com/jcdietrich/dotty-stackchan/releases/download/piper-voices}"

    if [ ! -f "$dest_dir/$onnx" ] || [ "$(wc -c < "$dest_dir/$onnx" | tr -d ' ')" -lt 1048576 ]; then
        dl_atomic "${base}/${onnx}" "$dest_dir/$onnx" 1048576 \
            || dl_atomic "${release_base}/${onnx}" "$dest_dir/$onnx" 1048576
    fi
    if [ ! -f "$dest_dir/$cfg" ] || ! jq empty "$dest_dir/$cfg" >/dev/null 2>&1; then
        (dl_atomic "${base}/${cfg}" "$dest_dir/$cfg" 100 \
            || dl_atomic "${release_base}/${cfg}" "$dest_dir/$cfg" 100)
        jq empty "$dest_dir/$cfg" >/dev/null 2>&1 || {
            rm -f "$dest_dir/$cfg"
            echo "ERROR: Invalid JSON in $dest_dir/$cfg" >&2
            return 1
        }
    fi
    echo "Piper ($PIPER_VOICE) ready."
}

case "$ASR_MODULE" in
    FunASR)       provision_sensevoice ;;
    WhisperLocal) provision_whisper ;;
    Wyoming)      echo "Wyoming ASR: remote server; skipping local ASR model download." ;;
    *)            echo "Unknown ASR module '$ASR_MODULE'; skipping ASR download." ;;
esac

if [ "$TTS_MODULE" = "LocalPiper" ]; then
    provision_piper
fi
