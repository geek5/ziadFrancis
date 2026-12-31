"""BigBeluga SMC: HH / LH / HL / LL swing labels."""
from __future__ import annotations

from backend.indicators.bigbeluga import BigBelugaSMC
from backend.indicators.base import IndicatorContext

from .conftest import zigzag, make_series


def _run(closes, **params):
    params.setdefault("swing_labels", True)
    ind = BigBelugaSMC(pivot_length=3, **params)
    series = make_series(closes, step=60)
    ind.initialize(IndicatorContext("MNQ", "1m"))
    for i in range(len(series)):
        ind.on_bar(series.bar(i), ind.ctx)
    return ind, series


def test_swing_labels_are_classified_against_the_previous_swing():
    # up 10, down to 7, up to 12 (HH), down to 8 (HL), up to 11 (LH), down to 5 (LL)
    closes = zigzag([(0, 10), (10, 20), (20, 7), (30, 12), (40, 8), (50, 11), (60, 5), (70, 9)])
    ind, _ = _run(closes)
    labels = [v for v in ind.get_visuals() if v["type"] == "label"]
    assert labels, "no swing label produced"
    assert {v["text"] for v in labels} <= {"HH", "LH", "HL", "LL"}

    highs = [v for v in labels if v["side"] == "high"]
    lows = [v for v in labels if v["side"] == "low"]
    assert len(highs) >= 2 and len(lows) >= 2

    for seq, side in ((highs, "flat"), (lows, "flat")):
        prev = None
        for v in seq:
            if prev is not None:
                if v["side"] == "high":
                    assert (v["text"] == "HH") == (v["price"] > prev)
                else:
                    assert (v["text"] == "LL") == (v["price"] < prev)
            prev = v["price"]


def test_swing_labels_are_published_only_once_confirmed():
    closes = zigzag([(0, 10), (10, 20), (20, 7), (30, 12), (40, 8), (50, 11), (60, 5), (70, 9)])
    ind, series = _run(closes)
    ts = list(series.ts)
    length = 3
    for v in ind.get_visuals():
        if v["type"] != "label":
            continue
        j = ts.index(v["startTime"])
        # the pivot is only known `length` bars later
        assert v["availableAt"] == ts[min(j + length, len(ts) - 1)]
        assert v["availableAt"] > v["startTime"]


def test_swing_labels_can_be_disabled():
    ind, _ = _run(zigzag([(0, 10), (10, 20), (20, 7), (30, 12)]), swing_labels=False)
    assert not [v for v in ind.get_visuals() if v["type"] == "label"]
