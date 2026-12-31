"""CHoCH entry with the stop trailed on every BOS."""
from __future__ import annotations

import pytest

from backend.tests.test_session_liquidity_choch import (
    PRE_MARKET_ONLY,
    RALLY_CHOCH,
    RANGE,
    SWEEP_LOW,
    build,
    ny,
    run,
)

STRATEGY = "session_liquidity_choch_trail"


def series_with_bos():
    path = (RANGE + SWEEP_LOW + RALLY_CHOCH
            + [101.2, 102.0, 102.8, 102.2, 102.6, 103.2, 104.0, 104.6, 104.0, 103.6,
               103.2, 102.8, 102.4]
            + [105.0, 106.0, 106.6, 106.0, 105.4, 105.0, 104.6, 104.2, 103.8, 103.4,
               103.0, 102.6] + [102.6] * 4)
    return build(path, ny(2025, 7, 1, 8, 0))


def test_entry_is_market_on_the_choch():
    trades, ctx = run(series_with_bos(), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert len(trades) == 1
    t = trades[0]
    assert t.direction == "long"
    # filled on the candle after the CHoCH confirmation
    assert t.entry_time > t.meta["chochTime"]
    assert any(l["message"] == "entry on CHoCH" for l in ctx.logs)
    # the initial stop is the protected level of the CHoCH
    assert t.meta["protectedLevel"] < t.entry_price
    risk = t.entry_price - t.meta["protectedLevel"]
    assert t.take_profit == pytest.approx(t.entry_price + 2 * risk, rel=0.02)


def test_stop_moves_on_each_bos():
    trades, ctx = run(series_with_bos(), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    moves = [l for l in ctx.logs if l["message"] == "stop moved on BOS"]
    assert moves, "a BOS after the entry must move the stop"
    assert all(m["level"] > trades[0].meta["protectedLevel"] for m in moves)
    # the stop only ever moves in favour of the position
    assert trades[0].stop_loss >= trades[0].meta["protectedLevel"]
