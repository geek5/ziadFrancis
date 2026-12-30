"""Fast timezone helpers.

Millions of bars go through the session logic, so the (relatively expensive)
``zoneinfo`` lookups are cached in 15-minute buckets.  A DST transition always
happens on a whole hour boundary, so bucketing is exact.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

BUCKET = 900  # 15 minutes


@dataclass
class TzInfo:
    tz: ZoneInfo

    def __post_init__(self) -> None:
        self._cache: dict[int, int] = {}

    def offset(self, ts: int) -> int:
        key = ts - (ts % BUCKET)
        off = self._cache.get(key)
        if off is None:
            dt = datetime.fromtimestamp(key, tz=self.tz)
            off = int(dt.utcoffset().total_seconds())
            self._cache[key] = off
        return off

    def local_seconds(self, ts: int) -> int:
        """Seconds since local midnight."""
        return (ts + self.offset(ts)) % 86400

    def minutes(self, ts: int) -> int:
        return self.local_seconds(ts) // 60

    def weekday(self, ts: int) -> int:
        """Monday=0 .. Sunday=6 in local time."""
        return ((ts + self.offset(ts)) // 86400 + 3) % 7

    def day_start_utc(self, ts: int) -> int:
        """UTC timestamp of local midnight of the day containing ``ts``."""
        return (ts + self.offset(ts)) - ((ts + self.offset(ts)) % 86400) - self.offset(ts)

    def iso(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, tz=self.tz).isoformat()

    def datetime(self, ts: int) -> datetime:
        return datetime.fromtimestamp(ts, tz=self.tz)


NY = TzInfo(ZoneInfo("America/New_York"))
CHICAGO = TzInfo(ZoneInfo("America/Chicago"))
UTC = TzInfo(ZoneInfo("UTC"))


def parse_hhmm(value: str) -> int:
    h, m = value.split(":")
    return int(h) * 60 + int(m)


def fmt_hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
