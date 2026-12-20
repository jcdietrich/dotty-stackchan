"""Tests for HAOS repository metadata and scripts/sync-haos.sh mirror parity."""

import json
import os
import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync-haos.sh"


def test_repository_metadata_matches():
    repo_json = json.loads((REPO_ROOT / "repository.json").read_text(encoding="utf-8"))
    repo_yaml = yaml.safe_load((REPO_ROOT / "repository.yaml").read_text(encoding="utf-8"))

    assert repo_json == repo_yaml
    assert repo_json["url"] == "https://github.com/jcdietrich/dotty-stackchan"
    assert repo_json["name"]
    assert repo_json["maintainer"]


def test_sync_haos_copies_runtime_and_excludes_secrets_and_tests(tmp_path):
    target = tmp_path / "app"
    env = {**os.environ, "DOTTY_HAOS_APP_DIR": str(target)}

    res = subprocess.run(
        ["bash", str(SYNC_SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr

    # Required runtime files present (including dotty-behaviour/logs Python package)
    assert (target / "dances.py").is_file()
    assert (target / "household.example.yaml").is_file()
    assert (target / "dotty-behaviour" / "main.py").is_file()
    assert (target / "dotty-behaviour" / "consumers" / "ha_mqtt.py").is_file()
    assert (target / "dotty-behaviour" / "logs" / "__init__.py").is_file()
    assert (target / "dotty-behaviour" / "assets" / "purr.opus").is_file()
    assert (target / "custom-providers" / "textUtils.py").is_file()
    assert (target / "custom-providers" / "xiaozhi-patches" / "ota_handler.py").is_file()

    # Excluded / retired files absent
    assert not (target / "bridge.py").exists()
    assert not (target / "bridge").exists()
    assert not (target / "dotty-behaviour" / ".venv").exists()
    assert not (target / "dotty-behaviour" / "tests").exists()
    assert not (target / "custom-providers" / "pi_voice").exists()
    assert not list(target.rglob("__pycache__"))
    assert not list(target.rglob(".env"))

    # --check passes immediately after sync
    check_ok = subprocess.run(
        ["bash", str(SYNC_SCRIPT), "--check"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_ok.returncode == 0, check_ok.stdout + check_ok.stderr

    # Mutating a mirrored file causes --check to fail
    (target / "dances.py").write_text("# drifted\n", encoding="utf-8")
    check_fail = subprocess.run(
        ["bash", str(SYNC_SCRIPT), "--check"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert check_fail.returncode != 0
