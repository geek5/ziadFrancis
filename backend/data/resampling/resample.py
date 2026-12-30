"""OHLCV aggregation to higher timeframes.

Rules
-----
* A ``15s`` source can be aggregated into any multiple of 15s (1m, 5m, 15m,
  1h, 1D ...).  It can **never** be used to build ``1s`` or ``5s``: those
  timeframes must come from real data or not be offered at all.
* Buckets are aligned on the UTC epoch for intraday timeframes.
* Empty buckets are skipped: no synthetic candle is ever created.
* Aggregation is causal: a candle only exists once its bucket has closed, so
  the last (incomplete) bucket is marked ``incomplete`` by callers that need it.
"""
from __future__ import annotations

import numpy as np

from ...core import timeframes as tf_mod
from ...core.types import BarSeries


class ResampleError(ValueError):
    pass


def bucket_starts(ts: np.ndarray, target: str) -> np.ndarray:
    """Return the bucket start (UTC epoch seconds) of every timestamp."""
    name = tf_mod.normalize(target)
    step = tf_mod.seconds(name)
    if name == "1W":
        # ISO week starting Monday 00:00 UTC
        return ts - ((ts - 3 * 86400) % (7 * 86400)) - 0
    return ts - (ts % step)


def resample(series: BarSeries, target: str) -> BarSeries:
    """Aggregate ``series`` into the ``target`` timeframe."""
    target = tf_mod.normalize(target)
    if target == series.timeframe:
        return series
    if not tf_mod.can_resample(series.timeframe, target):
        raise ResampleError(
            f"cannot build {target} from {series.timeframe}: "
            f"finest available data is {series.timeframe}"
        )
    if len(series) == 0:
        return BarSeries(series.ts, series.open, series.high, series.low,
                         series.close, series.volume, target, series.instrument)

    b = bucket_starts(series.ts, target)
    # boundaries where the bucket changes
    change = np.empty(b.shape[0], dtype=bool)
    change[0] = True
    change[1:] = b[1:] != b[:-1]
    starts = np.flatnonzero(change)
    ends = np.append(starts[1:], b.shape[0])
    first = starts
    last = ends - 1

    out_ts = b[starts]
    out_open = series.open[first]
    out_close = series.close[last]
    out_high = np.maximum.reduceat(series.high, starts)
    out_low = np.minimum.reduceat(series.low, starts)
    out_vol = np.add.reduceat(series.volume, starts)
    return BarSeries(out_ts, out_open, out_high, out_low, out_close, out_vol,
                     target, series.instrument)


def default_base_timeframe(instrument: str, target: str, available: list[str]) -> str:
    """Pick the coarsest available timeframe that can build ``target``."""
    target_s = tf_mod.seconds(target)
    candidates = []
    for tf in available:
        try:
            s = tf_mod.seconds(tf)
        except ValueError:
            continue
        if s <= target_s and target_s % s == 0:
            candidates.append((s, tf))
    if not candidates:
        raise ResampleError(
            f"no data available for {instrument} that can build {target}; "
            f"available: {available}"
        )
    # coarsest (largest seconds) but <= target
    return sorted(candidates)[-1][1]
