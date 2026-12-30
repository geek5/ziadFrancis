"""Timeframe helpers.

Every timeframe is expressed in seconds.  Ordering matters: a finer timeframe
can be aggregated into a coarser one, never the other way around.
"""
from __future__ import annotations

from dataclasses import dataclass

TIMEFRAMES: dict[str, int] = {
    "1s": 1,
    "5s": 5,
    "15s": 15,
    "30s": 30,
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
    "4h": 14400,
    "1D": 86400,
    "1W": 604800,
}

_ALIASES = {
    "1S": "1s", "5S": "5s", "15S": "15s", "30S": "30s",
    "1MIN": "1m", "1": "1m", "3MIN": "3m", "5MIN": "5m",
    "15MIN": "15m", "30MIN": "30m", "1H": "1h", "60m": "1h", "4H": "4h",
    "1d": "1D", "1D": "1D", "D": "1D", "1w": "1W",
}

# Timeframes that are *calendar* aligned (day / week) use UTC midnight.
CALENDAR_ALIGNED = {"1D", "1W"}


def normalize(tf: str) -> str:
    tf = tf.strip()
    if tf in TIMEFRAMES:
        return tf
    if tf.upper() in _ALIASES:
        return _ALIASES[tf.upper()]
    if tf in _ALIASES:
        return _ALIASES[tf]
    raise ValueError(f"unknown timeframe: {tf!r}")


def seconds(tf: str) -> int:
    return TIMEFRAMES[normalize(tf)]


def can_resample(source: str, target: str) -> bool:
    """True when `target` can be built from `source` (target >= source)."""
    return seconds(target) >= seconds(source) and seconds(target) % seconds(source) == 0


@dataclass(frozen=True)
class Timeframe:
    name: str
    seconds: int

    @property
    def is_calendar(self) -> bool:
        return self.name in CALENDAR_ALIGNED


def parse(tf: str) -> Timeframe:
    name = normalize(tf)
    return Timeframe(name, TIMEFRAMES[name])


def all_timeframes() -> list[str]:
    return list(TIMEFRAMES.keys())
