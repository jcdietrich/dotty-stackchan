#!/usr/bin/env bash
# Sync runtime files from repo root into hassio/dotty/app/ for HAOS App builds.
#
# Usage:
#   scripts/sync-haos.sh           # sync files into hassio/dotty/app/
#   scripts/sync-haos.sh --check   # verify hassio/dotty/app/ matches repo root (exit non-zero on drift)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${DOTTY_HAOS_APP_DIR:-$REPO_ROOT/hassio/dotty/app}"
CHECK_MODE=0

if [ "${1:-}" = "--check" ]; then
    CHECK_MODE=1
elif [ -n "${1:-}" ]; then
    echo "Usage: $0 [--check]" >&2
    exit 2
fi

sync_to_dir() {
    local dest="$1"
    rm -rf "$dest"
    mkdir -p "$dest/data"

    # Root runtime files
    cp "$REPO_ROOT/bridge.py" "$dest/bridge.py"
    cp "$REPO_ROOT/dances.py" "$dest/dances.py"
    cp "$REPO_ROOT/household.example.yaml" "$dest/household.example.yaml"
    if [ -f "$REPO_ROOT/data/agent-base-prompt.txt" ]; then
        cp "$REPO_ROOT/data/agent-base-prompt.txt" "$dest/data/agent-base-prompt.txt"
    else
        : > "$dest/data/agent-base-prompt.txt"
    fi

    # bridge/ (exclude caches, tests, env files)
    rsync -a --delete \
        --exclude='__pycache__/' \
        --exclude='*.pyc' \
        --exclude='.pytest_cache/' \
        --exclude='.ruff_cache/' \
        --exclude='tests/' \
        --exclude='.env' \
        --exclude='.env.*' \
        --exclude='.DS_Store' \
        "$REPO_ROOT/bridge/" "$dest/bridge/"

    # dotty-behaviour/ (KEEP dotty-behaviour/logs/ Python package; exclude .venv, tests, caches, env)
    rsync -a --delete \
        --exclude='.venv/' \
        --exclude='__pycache__/' \
        --exclude='*.pyc' \
        --exclude='.pytest_cache/' \
        --exclude='.ruff_cache/' \
        --exclude='tests/' \
        --exclude='.env' \
        --exclude='.env.*' \
        --exclude='.DS_Store' \
        "$REPO_ROOT/dotty-behaviour/" "$dest/dotty-behaviour/"

    # custom-providers/ (exclude tests, caches, env)
    rsync -a --delete \
        --exclude='__pycache__/' \
        --exclude='*.pyc' \
        --exclude='.pytest_cache/' \
        --exclude='.ruff_cache/' \
        --exclude='tests/' \
        --exclude='.env' \
        --exclude='.env.*' \
        --exclude='.DS_Store' \
        "$REPO_ROOT/custom-providers/" "$dest/custom-providers/"

    # personas/ and songs/
    rsync -a --delete \
        --exclude='.DS_Store' \
        "$REPO_ROOT/personas/" "$dest/personas/"
    rsync -a --delete \
        --exclude='.DS_Store' \
        "$REPO_ROOT/songs/" "$dest/songs/"
}

if [ "$CHECK_MODE" -eq 1 ]; then
    if [ ! -d "$TARGET_DIR" ]; then
        echo "ERROR: $TARGET_DIR does not exist. Run scripts/sync-haos.sh first." >&2
        exit 1
    fi
    TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/dotty-haos-sync.XXXXXX")"
    trap 'rm -rf "$TMP_DIR"' EXIT
    sync_to_dir "$TMP_DIR"
    if diff -rq "$TMP_DIR" "$TARGET_DIR"; then
        echo "OK: hassio/dotty/app/ is in sync with repo root."
        exit 0
    else
        echo "ERROR: hassio/dotty/app/ has drifted from repo root. Run scripts/sync-haos.sh." >&2
        exit 1
    fi
fi

sync_to_dir "$TARGET_DIR"
echo "Synced runtime files to $TARGET_DIR"
