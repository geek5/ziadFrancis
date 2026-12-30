"""Shared fixtures and synthetic data builders for the test-suite."""
from __future__ import annotations

import math

import numpy as np
import pytest

from backend.core.types import BarSeries


def make_series(closes, start: int = 1_750_000_000, step: int = 15,
                spread: float = 0.5, volume: float = 10.0,
                instrument: str = "MNQ", timeframe: str = "15s") -> BarSeries:
    """Build a BarSeries from a list of closes (deterministic, synthetic)."""
    closes = np.asarray(closes, dtype=float)
    n = len(closes)
    ts = start + np.arange(n) * step
    opens = np.empty(n)
    opens[0] = closes[0]
    opens[1:] = closes[:-1]
    highs = np.maximum(opens, closes) + spread
    lows = np.minimum(opens, closes) - spread
    vols = np.full(n, volume)
    return BarSeries(ts, opens, highs, lows, closes, vols, timeframe, instrument)


def make_flat(start: int, end: int, step: int = 15, price: float = 100.0) -> BarSeries:
    """Constant price series covering [start, end) — used for session tests."""
    n = int((end - start) // step)
    closes = np.full(n, price)
    return make_series(closes, start=start, step=step, spread=0.25)


def make_walk(n: int, seed: int = 7, start: int = 1_750_000_000, step: int = 15,
              price: float = 100.0, vol: float = 0.25) -> BarSeries:
    """Deterministic pseudo-random walk (reproducible with the same seed)."""
    rng = np.random.default_rng(seed)
    increments = rng.normal(0.0, vol, size=n)
    closes = price + np.cumsum(increments)
    return make_series(closes, start=start, step=step, spread=max(0.05, vol * 0.4))


def zigzag(points: list[tuple[int, float]]) -> list[float]:
    """Expand a piecewise-linear path into a list of closes."""
    out: list[float] = []
    for (i, p) in points:
        if not out:
            out.append(p)
            continue
        prev = out[-1]
        steps = i - len(out) + 1
        for k in range(1, steps + 1):
            out.append(round(prev + (p - prev) * (k / steps), 4))
    return out


@pytest.fixture
def walk_series() -> BarSeries:
    return make_walk(600, seed=11)


@pytest.fixture
def long_walk() -> BarSeries:
    return make_walk(3000, seed=3)
