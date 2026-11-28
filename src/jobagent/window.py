"""Operating window (default 06:00 until 00:00 Asia/Kolkata). Pure, deterministic, no I/O.

The scheduler (Stage 2) asks this class whether routine polling is allowed. Agents never decide it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class OperatingWindow:
    tz: ZoneInfo
    start: time
    end: time  # time(0, 0) means "midnight at the end of the day"

    def _local(self, now: datetime) -> datetime:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        return now.astimezone(self.tz)

    @property
    def _wraps(self) -> bool:
        """True when the window crosses (or ends exactly at) midnight, e.g. 06:00-00:00."""
        return self.end <= self.start

    def contains(self, now: datetime) -> bool:
        t = self._local(now).time().replace(tzinfo=None)
        if self.start == self.end:
            return True  # degenerate: treated as always-on
        if not self._wraps:
            return self.start <= t < self.end
        return t >= self.start or t < self.end

    def next_open(self, now: datetime) -> datetime:
        """The moment routine polling is (next) allowed. Returns `now` if already open."""
        local = self._local(now)
        if self.contains(local):
            return local
        candidate = datetime.combine(local.date(), self.start, tzinfo=self.tz)
        if candidate <= local:
            candidate += timedelta(days=1)
        return candidate

    def next_close(self, now: datetime) -> datetime | None:
        """When the current open period ends; None if the window is currently closed."""
        local = self._local(now)
        if not self.contains(local) or self.start == self.end:
            return None
        candidate = datetime.combine(local.date(), self.end, tzinfo=self.tz)
        if self._wraps and local.time().replace(tzinfo=None) >= self.start:
            candidate += timedelta(days=1)
        return candidate
