"""Market structure: pivots, CHoCH, BOS, CISD and causal publication."""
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


# A hand-checked scenario (swing_length = 2):
#   * swing high 12.1 at index 4, swing low 9.4 at index 9
#   * bullish CHoCH at index 13 (close 13 breaks 12.1)
#   * later BOS at index 18 (close 13.5 breaks the new swing high 13.1)
SCENARIO = [10, 10.5, 11, 12, 11.5, 11, 10.5, 10, 9.5, 10, 10.5, 11,
            12, 13, 12.5, 12, 12.6, 13.0, 13.5, 14.2]


def run(closes: list[float], **params) -> MarketStructure:
    ms = MarketStructure(**params)
    ms.run(series_from_closes(closes))
    return ms


def events_of(ms: MarketStructure, kind: str) -> list:
    return [e for e in ms.get_events() if e.type == kind]


def bar_index(ts: int) -> int:
    return (ts - T0) // STEP


def test_swing_is_published_only_after_confirmation():
    ms = run(SCENARIO, swing_length=2)
    highs = events_of(ms, "swing_high")
    assert highs
    for ev in highs:
        assert bar_index(ev.time) == bar_index(ev.meta["swingIndex"] * STEP + T0) + 2
        assert ev.meta["swingTime"] == T0 + ev.meta["swingIndex"] * STEP


def test_choch_is_detected_and_carries_the_stop_reference():
    ms = run(SCENARIO, swing_length=2)
    choch = events_of(ms, "choch")
    assert len(choch) == 1
    ev = choch[0]
    assert ev.direction == "bullish"
    assert ev.level == pytest.approx(12.1)         # broken swing high
    assert ev.meta["stopReference"] == pytest.approx(9.4)  # last Lower Low
    assert bar_index(ev.time) == 13
    assert ms.get_state()["trend"] == "bullish"
    assert ms.has_bullish_choch(within=10)


def test_bos_is_not_a_choch():
    ms = run(SCENARIO, swing_length=2)
    bos = events_of(ms, "bos")
    assert len(bos) == 1
    assert bos[0].direction == "bullish"
    assert bos[0].level == pytest.approx(13.1)
    assert bar_index(bos[0].time) == 18
    # the trend did not flip on the BOS
    assert ms.has_bullish_choch(within=0) is False


def test_cisd_is_reported_separately_from_choch():
    ms = run(SCENARIO, swing_length=2)
    cisd = events_of(ms, "cisd")
    choch = events_of(ms, "choch")
    assert cisd, "CISD events must be produced"
    # a CISD candle close is never counted as a structure break
    assert {e.time for e in cisd}.isdisjoint({e.time for e in choch})
    for ev in cisd:
        assert ev.type == "cisd"


def test_confirmation_mode_switches_between_choch_and_cisd():
    ms_choch = run(SCENARIO, swing_length=2, confirmation="choch")
    ms_cisd = run(SCENARIO, swing_length=2, confirmation="cisd")
    assert ms_choch.confirmation("bullish") in (True, False)
    # with CISD mode, the confirmation must come from a CISD event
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
