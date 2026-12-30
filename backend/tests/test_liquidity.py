"""Liquidity sweeps and equal highs / lows."""
from __future__ import annotations

import numpy as np

from backend.core.types import BarSeries
from backend.indicators.liquidity import EqualHighsLows, LiquiditySweeps

T0 = 1_750_000_000
STEP = 15


def build(bars) -> BarSeries:
    o = np.array([b[0] for b in bars], dtype=float)
    h = np.array([b[1] for b in bars], dtype=float)
    l = np.array([b[2] for b in bars], dtype=float)
    c = np.array([b[3] for b in bars], dtype=float)
    ts = T0 + np.arange(len(bars)) * STEP
    return BarSeries(ts, o, h, l, c, np.ones(len(bars)), "15s", "TEST")


# swing high 105 confirmed on bar 4 (swing_length=2), then swept on bar 6
SWEEP_SCENARIO = [
    (100, 101, 99.5, 100.5),    # 0
    (100.5, 102, 100, 101),     # 1
    (101, 105, 100.8, 104.5),   # 2  <- swing high 105
    (104.5, 104.6, 102.5, 103), # 3
    (103, 103.5, 101.5, 102),   # 4  (105 confirmed here)
    (102, 104, 101.8, 103.8),   # 5
    (103.8, 106, 103.5, 104.0), # 6  wick above 105 but closes back below -> sweep
]


def test_sweep_of_a_confirmed_swing_high():
    ind = LiquiditySweeps(swing_length=2)
    ind.run(build(SWEEP_SCENARIO))
    sweeps = [e for e in ind.get_events() if e.type == "sweep_high"]
    assert len(sweeps) == 1
    ev = sweeps[0]
    assert ev.level == 105.0
    assert ev.direction == "bearish"
    assert ev.time == T0 + 6 * STEP
    pool = ind.levels[0]
    assert pool.swept_at == T0 + 6 * STEP
    assert pool.status == "swept"


def test_a_close_beyond_the_level_is_not_a_sweep():
    """Taking liquidity requires a wick beyond and a close back inside."""
    bars = list(SWEEP_SCENARIO)
    bars[-1] = (103.8, 106, 103.5, 105.9)  # closes above 105 -> continuation, not a sweep
    ind = LiquiditySweeps(swing_length=2)
    ind.run(build(bars))
    assert not [e for e in ind.get_events() if e.type == "sweep_high"]


def test_first_sweep_timestamp_is_kept():
    bars = list(SWEEP_SCENARIO)
    bars.append((104, 107, 103.9, 104.1))  # a second sweep later
    ind = LiquiditySweeps(swing_length=2)
    ind.run(build(bars))
    sweeps = [e for e in ind.get_events() if e.type == "sweep_high"]
    assert sweeps[0].time == T0 + 6 * STEP
    assert ind.levels[0].swept_at == T0 + 6 * STEP


def test_equal_highs_create_a_pool_when_touched_twice():
    bars = [
        (100, 101, 99, 100),         # 0
        (100, 102, 99.9, 101),       # 1
        (101, 105, 100.8, 104),      # 2  <- swing high 105
        (104, 104, 102, 103),        # 3
        (103, 103.5, 102.5, 103.2),  # 4  (105 confirmed)
        (103.2, 105.05, 103, 104),   # 5  <- second swing high ~105
        (104, 104.2, 102, 102.5),    # 6
        (102.5, 102.8, 101, 101.5),  # 7  (equal high confirmed)
    ]
    ind = EqualHighsLows(swing_length=2, tolerance_ticks=4, tick_size=0.25)
    ind.run(build(bars))
    pools = [p for p in ind.pools if p.touches >= 2]
    assert pools, "two equal highs must create one pool"
    assert pools[0].kind == "high"
    assert abs(pools[0].price - 105.0) < 1.5


def test_equal_high_pool_is_swept_when_traded_through():
    bars = [
        (100, 101, 99, 100),
        (100, 102, 99.9, 101),
        (101, 105, 100.8, 104),      # swing high 105
        (104, 104, 102, 103),
        (103, 103.5, 102.5, 103.2),
        (103.2, 105.05, 103, 104),   # equal high
        (104, 104.2, 102, 102.5),
        (102.5, 102.8, 101, 101.5),
        (101.5, 106, 101.4, 102.0),  # sweeps the pool and closes back below
    ]
    ind = EqualHighsLows(swing_length=2, tolerance_ticks=4, tick_size=0.25)
    ind.run(build(bars))
    sweeps = [e for e in ind.get_events() if e.type == "sweep_high"]
    assert sweeps and sweeps[-1].meta.get("equal") is True
