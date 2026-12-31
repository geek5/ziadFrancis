"""Order Blocks — the boxes must cover candles only, never the chart edge."""
from __future__ import annotations

import numpy as np

from backend.core.types import BarSeries
from backend.indicators.order_blocks import OrderBlocks

T0 = 1_750_000_000
STEP = 60


def noisy_series(n: int = 400, seed: int = 7) -> BarSeries:
    rng = np.random.default_rng(seed)
    closes = 20_000 + np.cumsum(rng.normal(0, 4, n)) + np.linspace(0, 120, n)
    opens = np.concatenate([[closes[0]], closes[:-1]])
    highs = np.maximum(opens, closes) + rng.uniform(0.5, 4, n)
    lows = np.minimum(opens, closes) - rng.uniform(0.5, 4, n)
    ts = T0 + np.arange(n) * STEP
    return BarSeries(ts, opens, highs, lows, closes, np.ones(n), "1m", "TEST")


def test_order_block_boxes_end_on_candles_and_never_on_the_chart_edge():
    ind = OrderBlocks()
    ind.run(noisy_series())
    rects = [v for v in ind.get_visuals() if v["type"] == "rectangle"]
    assert rects, "the series is supposed to produce order blocks"
    assert all(v["endTime"] is not None for v in rects)
    assert not any(v["extendRight"] for v in rects)
    by_id = {v["id"]: v for v in rects}
    for v in rects:
        assert v["availableAt"] <= v["endTime"], "no future bar is ever exposed"
    for ob in ind.blocks:
        box = by_id.get(f"ob:{ob.oid}")
        assert box is not None
        if ob.status == "invalidated":
            assert box["endTime"] == ob.invalidated_at
        elif ob.status == "mitigated":
            assert box["endTime"] == ob.mitigated_at
        else:
            assert box["endTime"] == ind.ts[-1], "an active block ends on the last candle"
