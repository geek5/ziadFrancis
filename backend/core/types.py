"""Core data types shared by every module."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np


@dataclass(slots=True)
class Bar:
    """A single OHLCV candle.

    ``t`` is the *open* time of the candle, in UTC epoch seconds.
    """

    t: int
    o: float
    h: float
    l: float
    c: float
    v: float
    index: int = 0

    @property
    def close_time(self) -> int:
        return self.t  # the close time is derived from the timeframe by the caller


class BarSeries:
    """Columnar OHLCV series stored as numpy arrays.

    Candles are always sorted by time and each timestamp is the candle open.
    """

    __slots__ = ("ts", "open", "high", "low", "close", "volume", "timeframe", "instrument")

    def __init__(
        self,
        ts: np.ndarray,
        open_: np.ndarray,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        volume: np.ndarray,
        timeframe: str = "15s",
        instrument: str = "",
    ):
        self.ts = np.ascontiguousarray(ts, dtype=np.int64)
        self.open = np.ascontiguousarray(open_, dtype=np.float64)
        self.high = np.ascontiguousarray(high, dtype=np.float64)
        self.low = np.ascontiguousarray(low, dtype=np.float64)
        self.close = np.ascontiguousarray(close, dtype=np.float64)
        self.volume = np.ascontiguousarray(volume, dtype=np.float64)
        self.timeframe = timeframe
        self.instrument = instrument

    def __len__(self) -> int:
        return int(self.ts.shape[0])

    def bar(self, i: int) -> Bar:
        return Bar(
            int(self.ts[i]), float(self.open[i]), float(self.high[i]),
            float(self.low[i]), float(self.close[i]), float(self.volume[i]), i,
        )

    def slice(self, start: int = 0, stop: int | None = None) -> "BarSeries":
        return BarSeries(
            self.ts[start:stop], self.open[start:stop], self.high[start:stop],
            self.low[start:stop], self.close[start:stop], self.volume[start:stop],
            self.timeframe, self.instrument,
        )

    def mask(self, mask: np.ndarray) -> "BarSeries":
        return BarSeries(
            self.ts[mask], self.open[mask], self.high[mask], self.low[mask],
            self.close[mask], self.volume[mask], self.timeframe, self.instrument,
        )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        if len(self) == 0:
            return f"<BarSeries {self.instrument} {self.timeframe} empty>"
        return (
            f"<BarSeries {self.instrument} {self.timeframe} n={len(self)} "
            f"first={int(self.ts[0])} last={int(self.ts[-1])}>"
        )

    @classmethod
    def concat(cls, parts: Iterable["BarSeries"]) -> "BarSeries":
        parts = [p for p in parts if len(p)]
        if not parts:
            return cls(*(np.array([], dtype=np.int64),) + tuple(np.array([], dtype=np.float64) for _ in range(5)))
        return cls(
            np.concatenate([p.ts for p in parts]),
            np.concatenate([p.open for p in parts]),
            np.concatenate([p.high for p in parts]),
            np.concatenate([p.low for p in parts]),
            np.concatenate([p.close for p in parts]),
            np.concatenate([p.volume for p in parts]),
            parts[0].timeframe,
            parts[0].instrument,
        )
