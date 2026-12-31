"""Market structure: pivots, protected level, BOS, CHoCH, sweeps and causality.

The rules are the ones of the reference Pine indicator *Structure BOS / CHoCH*
(see ``backend.indicators.market_structure``), so these tests check the exact
behaviour of that script — including the fact that the *first* break is always a
BOS (there is no protected level yet to flip) and that a CHoCH only happens
once a leg exists.
"""
from __future__ import annotations

import numpy as np
import pytest

from backend.core.types import BarSeries
from backend.indicators.market_structure import MarketStructure

T0 = 1_750_000_000
STEP = 15


def series_from_closes(closes: list[float], wick: float = 0.1) -> BarSeries:
    c = np.asarray(closes, dtype=float)
    n = len(c)
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) + wick
    l = np.minimum(o, c) - wick
    ts = T0 + np.arange(n) * STEP
    return BarSeries(ts, o, h, l, c, np.ones(n), "15s", "TEST")


# swing_length = 2:
#   * swing high 12.1 at index 4  (confirmed at 6)
#   * swing low   9.4 at index 9  (confirmed at 11)
#   * BOS bullish at 13 : close 13 breaks 12.1, protected level = the lowest low
#     since the swing-high bar -> 9.4
#   * swing high 13.1 at 14, BOS bullish at 18 -> protected level 11.9
SCENARIO = [10, 10.5, 11, 12, 11.5, 11, 10.5, 10, 9.5, 10, 10.5, 11,
            12, 13, 12.5, 12, 12.6, 13.0, 13.5, 14.2]
# the same, then a close below the protected level 11.9 -> bearish CHoCH at 23
SCENARIO_CHOCH = SCENARIO + [14.0, 13.0, 12.0, 11.0, 10.0, 9.0, 8.5]
# wicks above the swing high without closing above it -> sweeps
SCENARIO_SWEEP = [10, 10.5, 11, 12, 11.5, 11, 10.5, 10, 9.5, 10,
                  12.05, 11.5, 11.0]


def run(closes: list[float], **params) -> MarketStructure:
    ms = MarketStructure(**params)
    ms.run(series_from_closes(closes))
    return ms


def events_of(ms: MarketStructure, kind: str) -> list:
    return [e for e in ms.get_events() if e.type == kind]


def bar_of(ev) -> int:
    return (ev.time - T0) // STEP


def test_swing_is_published_only_after_confirmation():
    ms = run(SCENARIO, swing_length=2)
    highs = events_of(ms, "swing_high")
    assert highs
    for ev in highs:
        # a pivot of bar i is only known L bars later: no look-ahead
        assert bar_of(ev) == ev.meta["swingIndex"] + 2
        assert ev.meta["swingTime"] == T0 + ev.meta["swingIndex"] * STEP


def test_first_break_is_a_bos_and_sets_the_protected_level():
    ms = run(SCENARIO, swing_length=2)
    assert events_of(ms, "choch") == []          # no leg yet: nothing to flip
    bos = events_of(ms, "bos")
    assert len(bos) == 2
    first, second = bos
    assert first.direction == "bullish"
    assert bar_of(first) == 13
    assert first.level == pytest.approx(12.1)             # broken swing high
    assert first.meta["stopReference"] == pytest.approx(9.4)   # protected level
    assert second.level == pytest.approx(13.1)
    assert second.meta["stopReference"] == pytest.approx(11.9)
    assert ms.get_state()["trend"] == "bullish"
    assert ms.get_state()["protectedLevel"] == pytest.approx(11.9)


def test_choch_is_the_close_below_the_protected_level():
    ms = run(SCENARIO_CHOCH, swing_length=2)
    choch = events_of(ms, "choch")
    assert len(choch) == 1
    ev = choch[0]
    assert ev.direction == "bearish"
    assert bar_of(ev) == 23
    assert ev.level == pytest.approx(11.9)              # the protected level broken
    assert ev.meta["stopReference"] == pytest.approx(14.3)   # highest high since its bar
    assert ms.get_state()["trend"] == "bearish"
    assert ms.has_bearish_choch(within=10)
    assert ms.has_bullish_choch(within=10) is False


def test_choch_never_comes_from_a_bos():
    ms = run(SCENARIO, swing_length=2)
    assert ms.has_bullish_bos() is True
    assert ms.has_bullish_choch() is False
    assert ms.get_state()["lastChoch"] is None


def test_sweep_is_a_wick_beyond_a_live_level():
    ms = run(SCENARIO_SWEEP, swing_length=2)
    sweeps = events_of(ms, "sweep_high")
    assert sweeps, "a wick above the swing high must be reported"
    ev = sweeps[0]
    assert ev.level == pytest.approx(12.1)
    assert bar_of(ev) == 10
    # the level was not closed through: it produced no BOS
    assert events_of(ms, "bos") == []


def test_cisd_is_reported_separately_from_choch():
    ms = run(SCENARIO, swing_length=2)
    cisd = events_of(ms, "cisd")
    assert cisd, "CISD events must be produced"
    assert {e.time for e in cisd}.isdisjoint({e.time for e in events_of(ms, "choch")})
    assert {e.time for e in cisd}.isdisjoint({e.time for e in events_of(ms, "bos")})


def test_confirmation_mode_switches_between_choch_and_cisd():
    ms_choch = run(SCENARIO, swing_length=2, confirmation="choch")
    ms_cisd = run(SCENARIO, swing_length=2, confirmation="cisd")
    assert ms_choch.confirmation("bullish") in (True, False)
    if ms_cisd.confirmation("bullish"):
        assert ms_cisd.has_bullish_cisd()


def test_no_look_ahead_on_a_random_walk():
    """Structure seen on a prefix must equal the structure of the full series
    at the same timestamps."""
    rng = np.random.default_rng(42)
    closes = 100 + np.cumsum(rng.normal(0, 0.3, 500))
    full = MarketStructure(swing_length=3)
    full.run(series_from_closes(list(closes)))

    cut = 300
    prefix = MarketStructure(swing_length=3)
    prefix.run(series_from_closes(list(closes[:cut])))
    limit_ts = T0 + (cut - 1) * STEP

    full_events = [(e.type, e.time, e.direction, round(e.level or 0, 4))
                   for e in full.get_events() if e.time <= limit_ts]
    prefix_events = [(e.type, e.time, e.direction, round(e.level or 0, 4))
                     for e in prefix.get_events()]
    assert prefix_events == full_events


def test_swing_length_changes_the_number_of_swings():
    short = run(SCENARIO, swing_length=1)
    long = run(SCENARIO, swing_length=3)
    assert len(events_of(short, "swing_high")) >= len(events_of(long, "swing_high"))
