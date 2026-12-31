"""FVG / IFVG and Volume Imbalance — separately defined, separately tested."""
from __future__ import annotations

import numpy as np

from backend.core.types import BarSeries
from backend.indicators.fvg import FairValueGap
from backend.indicators.volume_imbalance import VolumeImbalance

T0 = 1_750_000_000
STEP = 15


def build(bars: list[tuple[float, float, float, float]]) -> BarSeries:
    o = np.array([b[0] for b in bars], dtype=float)
    h = np.array([b[1] for b in bars], dtype=float)
    l = np.array([b[2] for b in bars], dtype=float)
    c = np.array([b[3] for b in bars], dtype=float)
    ts = T0 + np.arange(len(bars)) * STEP
    return BarSeries(ts, o, h, l, c, np.ones(len(bars)), "15s", "TEST")


def test_bullish_fvg_is_created_and_marked_not_before_its_close():
    # 3 candles: high[0]=101, low[2]=103 -> gap [101, 103]
    bars = [
        (100, 101, 99, 100.5),
        (100.5, 103.5, 100, 103),
        (103, 104, 103, 103.5),
    ]
    ind = FairValueGap(min_atr=0.0)
    ind.run(build(bars))
    zones = [z for z in ind.zones]
    assert len(zones) == 1
    z = zones[0]
    assert z.direction == "bullish"
    assert z.bottom == 101 and z.top == 103
    assert z.available_at == T0 + 2 * STEP, "published at the close of candle 2"
    assert z.start_time == T0


def test_bearish_fvg_is_the_mirror_image():
    bars = [
        (104, 105, 103, 104),      # high = 105
        (104, 104, 100.5, 101),
        (101, 101.5, 100, 100.5),  # high[2] = 101.5 < low[0] = 103
    ]
    ind = FairValueGap()
    ind.run(build(bars))
    assert len(ind.zones) == 1
    z = ind.zones[0]
    assert z.direction == "bearish"
    assert z.top == 103 and z.bottom == 101.5


def test_fvg_mitigation_and_inversion_produce_an_ifvg():
    bars = [
        (100, 101, 99, 100.5),
        (100.5, 103.5, 100, 103),
        (103, 104, 103, 103.5),   # gap [101, 103] created
        (103, 103.2, 102, 102.2), # trades back into the gap -> mitigated
        (102.2, 102.4, 101.4, 101.8),  # still inside the gap
        (101.8, 102.0, 100.4, 100.6),  # closes below 101 -> invalidated -> IFVG
    ]
    ind = FairValueGap(mitigation="close", inverse=True)
    ind.run(build(bars))
    z = ind.zones[0]
    assert z.status == "invalidated"
    assert z.mitigated_at == T0 + 3 * STEP
    assert z.invalidated_at == T0 + 5 * STEP
    assert len(ind.ifvgs) == 1
    inv = ind.ifvgs[0]
    assert inv.direction == "bearish", "an invalidated bullish FVG flips polarity"
    assert inv.top == z.top and inv.bottom == z.bottom
    kinds = [e.type for e in ind.get_events()]
    assert "fvg" in kinds and "ifvg" in kinds


def _rects(ind: FairValueGap) -> dict[str, dict]:
    return {v["id"]: v for v in ind.get_visuals() if v["type"] == "rectangle"}


def test_fvg_box_spans_only_the_three_candles_of_the_pattern():
    bars = [
        (100, 101, 99, 100.5),         # candle 1 (t0)
        (100.5, 103.5, 100, 103),      # candle 2
        (103, 104, 103, 103.5),        # candle 3 -> gap [101, 103] formed
        (103, 103.2, 102, 102.2),      # mitigated
        (102.2, 102.4, 101.4, 101.8),
        (101.8, 102.0, 100.4, 100.6),  # invalidated
        (100.6, 101.0, 100.2, 100.4),  # one more candle afterwards
    ]
    ind = FairValueGap(mitigation="close", inverse=True)
    ind.run(build(bars))
    rects = _rects(ind)
    z = ind.zones[0]
    gap = rects[f"fvg:gap:{z.zid}"]
    assert gap["startTime"] == T0, "left edge = candle 1 of the pattern"
    assert gap["endTime"] == T0 + 2 * STEP, "right edge = candle 3, nothing more"
    assert gap["extendRight"] is False
    assert gap["style"]["borderSides"] == "tb", "two thin horizontal edges only"
    assert gap["availableAt"] == T0 + 2 * STEP
    inv = ind.ifvgs[0]
    inv_box = rects[f"fvg:inv:{inv.zid}"]
    assert inv_box["startTime"] == T0 + 3 * STEP, "an IFVG spans its own 3 candles"
    assert inv_box["endTime"] == T0 + 5 * STEP
    for v in rects.values():
        assert v["endTime"] is not None
        assert v["extendRight"] is False
        assert v["style"]["borderSides"] == "tb"


def test_fvg_boxes_never_grow_with_later_candles():
    bars = [
        (100, 101, 99, 100.5),
        (100.5, 103.5, 100, 103),
        (103, 104, 103, 103.5),        # gap [101, 103]; candles 4 and 5 never touch it
        (103.4, 104.5, 103.2, 104.0),
        (103.3, 104.4, 103.1, 104.1),
    ]
    ind = FairValueGap(mitigation="wick", inverse=True)
    ind.run(build(bars))
    z = ind.zones[0]
    assert z.status == "active"
    box = _rects(ind)[f"fvg:gap:{z.zid}"]
    assert box["endTime"] == T0 + 2 * STEP, "compact: the box never chases the last candle"
    assert box["extendRight"] is False
    assert box["availableAt"] == T0 + 2 * STEP
    # no midline by default any more: the zone is only a fill + 2 edges
    assert not [v for v in ind.get_visuals() if v["id"].endswith(":mid")]


def test_fvg_midline_when_enabled_stays_inside_the_box():
    bars = [
        (100, 101, 99, 100.5),
        (100.5, 103.5, 100, 103),
        (103, 104, 103, 103.5),
        (103.4, 104.5, 103.2, 104.0),
    ]
    ind = FairValueGap(mitigation="wick", show_midline=True)
    ind.run(build(bars))
    mid = next(v for v in ind.get_visuals() if v["id"].endswith(":mid"))
    assert mid["startTime"] == T0 and mid["endTime"] == T0 + 2 * STEP
    assert mid["extendRight"] is False


def test_volume_imbalance_is_a_body_gap_not_a_wick_gap():
    # body gap [100, 102] but the wicks still overlap (low[1] = 99.5 <= high[0] = 100.5)
    bars = [
        (99.5, 100.5, 99.0, 100.0),
        (102.0, 102.5, 99.5, 102.2),
    ]
    vi = VolumeImbalance()
    vi.run(build(bars))
    assert len(vi.items) == 1
    it = vi.items[0]
    assert it.direction == "bullish"
    assert it.bottom == 100.0 and it.top == 102.0

    # an FVG on the same data must NOT be created: no 3-candle wick gap
    fvg = FairValueGap()
    fvg.run(build(bars))
    assert len(fvg.zones) == 0


def test_volume_imbalance_is_distinct_from_fvg_on_a_real_gap():
    bars = [
        (100, 101, 99, 100.5),
        (100.5, 103.5, 100, 103),
        (103, 104, 103, 103.5),
    ]
    vi = VolumeImbalance()
    vi.run(build(bars))
    fvg = FairValueGap()
    fvg.run(build(bars))
    # the FVG exists (wick gap). The VI depends on the body gap between bars 1->2:
    # open[2]=103 == close[1]=103 -> no body gap here
    assert len(fvg.zones) == 1
    assert all(it.top - it.bottom > 0 for it in vi.items)


def test_volume_imbalance_box_stops_on_its_candles():
    bars = [
        (99.5, 102.5, 99.0, 100.0),
        (102.0, 102.5, 101.5, 102.2),   # bullish VI [100, 102] created at T0 + STEP
        (101.5, 101.6, 101.0, 101.2),   # still open
        (101.2, 101.3, 100.4, 100.8),   # still open: it stops on the last candle
    ]
    vi = VolumeImbalance()
    vi.run(build(bars))
    box = next(v for v in vi.get_visuals() if v["id"] == "vi:1")
    assert box["status"] == "active"
    assert box["endTime"] == T0 + 3 * STEP
    assert box["extendRight"] is False
    # once filled, the box freezes on the filling candle
    filled = bars + [(100.8, 100.9, 99.5, 99.8)]
    vi2 = VolumeImbalance()
    vi2.run(build(filled))
    box2 = next(v for v in vi2.get_visuals() if v["id"] == "vi:1")
    assert box2["status"] == "invalidated"
    assert box2["endTime"] == T0 + 4 * STEP == vi2.items[0].filled_at
    assert box2["extendRight"] is False


def test_volume_imbalance_is_filled_when_price_closes_through():
    bars = [
        (99.5, 102.5, 99.0, 100.0),     # wide upper wick: the wicks will still overlap
        (102.0, 102.5, 101.5, 102.2),   # body gap [100, 102] -> VI published at this close
        (101.5, 101.6, 100.4, 100.8),   # still inside the gap
        (100.8, 100.9, 99.5, 99.8),     # closes below 100 -> filled
    ]
    vi = VolumeImbalance()
    vi.run(build(bars))
    assert vi.items[0].direction == "bullish"
    assert vi.items[0].status == "filled"
    assert vi.items[0].filled_at == T0 + 3 * STEP
    assert all(i.direction != "bullish" for i in vi.active())
