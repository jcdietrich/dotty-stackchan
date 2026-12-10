"""Tests for SleepWindow parsing and SleepScheduler consumer."""

from __future__ import annotations

import datetime as dt

from consumers.sleep_scheduler import SleepWindow, parse_sleep_windows


def test_parse_sleep_windows_default() -> None:
    windows = parse_sleep_windows("20:00-08:00,14:00-15:00")
    assert windows == (
        SleepWindow(dt.time(20, 0), dt.time(8, 0)),
        SleepWindow(dt.time(14, 0), dt.time(15, 0)),
    )


def test_sleep_window_overnight_boundaries() -> None:
    bedtime = SleepWindow(dt.time(20, 0), dt.time(8, 0))
    assert bedtime.contains(dt.time(19, 59)) is False
    assert bedtime.contains(dt.time(20, 0)) is True
    assert bedtime.contains(dt.time(23, 59)) is True
    assert bedtime.contains(dt.time(0, 0)) is True
    assert bedtime.contains(dt.time(7, 59)) is True
    assert bedtime.contains(dt.time(8, 0)) is False


def test_sleep_window_same_day_boundaries() -> None:
    nap = SleepWindow(dt.time(14, 0), dt.time(15, 0))
    assert nap.contains(dt.time(13, 59)) is False
    assert nap.contains(dt.time(14, 0)) is True
    assert nap.contains(dt.time(14, 59)) is True
    assert nap.contains(dt.time(15, 0)) is False


def test_parse_sleep_windows_empty_and_malformed() -> None:
    assert parse_sleep_windows("") == ()
    assert parse_sleep_windows("   ") == ()
    assert parse_sleep_windows("bad, 25:00-08:00, 14:00-14:00, 14:00-15:00") == (
        SleepWindow(dt.time(14, 0), dt.time(15, 0)),
    )
