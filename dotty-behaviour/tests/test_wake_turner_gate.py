"""WakeWordTurner is off by default — firmware BodyLanguageModifier::listen()
now owns pre-speech directional perk-up so servos stay silent during ASR."""
from __future__ import annotations

import importlib

import config


def test_wake_turner_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("WAKE_TURN_ENABLED", raising=False)
    try:
        assert importlib.reload(config).WAKE_TURN_ENABLED is False
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_wake_turner_opt_in(monkeypatch) -> None:
    monkeypatch.setenv("WAKE_TURN_ENABLED", "1")
    try:
        assert importlib.reload(config).WAKE_TURN_ENABLED is True
    finally:
        monkeypatch.undo()
        importlib.reload(config)
