"""Lifespan wiring tests for dotty-behaviour."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

import config
import main


def _task_names_for(
    monkeypatch,
    tmp_path: Path,
    *,
    enabled: bool,
    windows: str,
) -> list[str]:
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "HOUSEHOLD_YAML_PATH", str(tmp_path / "household.yaml"))
    monkeypatch.setattr(config, "GREETER_STATE_PATH", str(tmp_path / "greeter.json"))
    monkeypatch.setattr(config, "CALENDAR_IDS", ())
    monkeypatch.setattr(config, "SLEEP_SCHEDULE_ENABLED", enabled)
    monkeypatch.setattr(config, "SLEEP_SCHEDULE_WINDOWS", windows)
    with TestClient(main.app):
        return [t.get_name() for t in main.app.state.consumer_tasks]


def test_lifespan_starts_sleep_scheduler_when_enabled(monkeypatch, tmp_path: Path) -> None:
    names = _task_names_for(
        monkeypatch, tmp_path, enabled=True, windows="20:00-08:00,14:00-15:00"
    )
    assert "SleepScheduler" in names


def test_lifespan_omits_sleep_scheduler_when_disabled(monkeypatch, tmp_path: Path) -> None:
    names = _task_names_for(
        monkeypatch, tmp_path, enabled=False, windows="20:00-08:00,14:00-15:00"
    )
    assert "SleepScheduler" not in names


def test_lifespan_omits_sleep_scheduler_when_windows_empty(monkeypatch, tmp_path: Path) -> None:
    names = _task_names_for(monkeypatch, tmp_path, enabled=True, windows="")
    assert "SleepScheduler" not in names
