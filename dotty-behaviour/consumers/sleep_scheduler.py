"""Sleep scheduler — automatic bedtime and naptime windows in local time.

During configured half-open local-time windows ``[start, end)`` (default
bedtime 20:00–08:00 and naptime 14:00–15:00), Dotty defaults to privacy
``sleep`` unless explicitly woken. Active states (talk, story_time, dance,
security) and active perception (face_present, listening) are never
interrupted at window start; sleep waits until quiet ``idle``. An explicit
wake mid-window stays awake while active and returns to ``sleep`` after
``wake_idle_sec`` (default 15 min) of quiet ``idle``. Exiting a window wakes
a sleeping device silently to ``idle`` without disturbing manual daytime
sleeps initiated outside scheduled windows.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

log = logging.getLogger("dotty-behaviour.consumers.sleep_scheduler")


@dataclass(frozen=True)
class SleepWindow:
    """Half-open local-time window ``[start, end)``."""

    start: dt.time
    end: dt.time

    def contains(self, t: dt.time) -> bool:
        if self.start < self.end:
            return self.start <= t < self.end
        # Overnight wrap-around (e.g. 20:00-08:00)
        return t >= self.start or t < self.end


def _parse_hhmm(raw: str) -> dt.time | None:
    parts = raw.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return dt.time(hour, minute)


def parse_sleep_windows(raw: str) -> tuple[SleepWindow, ...]:
    """Parse comma-separated ``HH:MM-HH:MM`` local-time windows.

    Malformed or zero-length (``start == end``) tokens are logged and skipped.
    """
    windows: list[SleepWindow] = []
    for token in (raw or "").split(","):
        token = token.strip()
        if not token:
            continue
        parts = token.split("-")
        if len(parts) != 2:
            log.warning("sleep_scheduler: ignoring malformed window %r", token)
            continue
        start = _parse_hhmm(parts[0])
        end = _parse_hhmm(parts[1])
        if start is None or end is None or start == end:
            log.warning("sleep_scheduler: ignoring invalid window %r", token)
            continue
        windows.append(SleepWindow(start=start, end=end))
    return tuple(windows)
