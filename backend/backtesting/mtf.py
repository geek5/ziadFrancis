"""Higher-timeframe aggregation for multi-timeframe strategies.

Only *closed* higher timeframe candles are ever published: the aggregated bar
is returned when the first bar of the next bucket arrives, which is exactly
when a real chart would confirm it.
"""
from __future__ import annotations

from ..core import timeframes as tf_mod
from ..core.types import Bar


class TimeframeAggregator:
    def __init__(self, timeframe: str):
        self.timeframe = tf_mod.normalize(timeframe)
        self.seconds = tf_mod.seconds(self.timeframe)
        self._bucket: int | None = None
        self._cur: dict | None = None
        self._index = 0

    def add(self, bar: Bar) -> Bar | None:
        """Feed a base bar; returns the previous bucket when it closes."""
        bucket = bar.t - (bar.t % self.seconds)
        closed: Bar | None = None
        if self._bucket is None:
            self._bucket = bucket
        elif bucket != self._bucket:
            if self._cur is not None:
                c = self._cur
                closed = Bar(t=c["t"], o=c["o"], h=c["h"], l=c["l"], c=c["c"],
                             v=c["v"], index=self._index)
                self._index += 1
            self._bucket = bucket
            self._cur = None
        if self._cur is None:
            self._cur = {"t": bucket, "o": bar.o, "h": bar.h, "l": bar.l,
                         "c": bar.c, "v": bar.v}
        else:
            c = self._cur
            c["h"] = max(c["h"], bar.h)
            c["l"] = min(c["l"], bar.l)
            c["c"] = bar.c
            c["v"] += bar.v
        return closed

    def flush(self) -> Bar | None:
        c = self._cur
        if c is None:
            return None
        self._cur = None
        return Bar(t=c["t"], o=c["o"], h=c["h"], l=c["l"], c=c["c"], v=c["v"],
                   index=self._index)
