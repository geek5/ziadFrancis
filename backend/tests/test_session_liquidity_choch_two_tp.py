"""Two contracts on the same limit: contract 1 keeps the candle-extreme target,
contract 2 targets 2R from its fill."""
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

STRATEGY = "session_liquidity_choch_two_tp"
TICK = 0.25
BUFFER = 2 * TICK


def series_with_pullback(pull: list[float]):
    path = RANGE + SWEEP_LOW + RALLY_CHOCH + pull + [101.0, 102.0, 103.0, 104.0, 105.0,
                                                     106.0, 107.0] + [107.0] * 10
    return build(path, ny(2025, 7, 1, 8, 0))


def test_two_contracts_share_the_entry_and_the_stop():
    trades, ctx = run(series_with_pullback([100.2, 100.0, 100.1]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    assert sorted(t.meta["leg"] for t in trades) == ["c1", "c2"]
    c1, c2 = {t.meta["leg"]: t for t in trades}["c1"], {t.meta["leg"]: t for t in trades}["c2"]
    assert c1.entry_price == pytest.approx(c2.entry_price), "same limit, same fill"
    assert c1.stop_loss == pytest.approx(c2.stop_loss), "one structural stop"
    dual = ctx.get("dual")
    assert c1.take_profit == pytest.approx(dual["tp1"]), "contract 1 → candle extreme"
    assert ctx.get("placed") == 2


def test_second_contract_targets_two_r_from_its_fill():
    trades, ctx = run(series_with_pullback([100.2, 100.0, 100.1]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    c2 = next(t for t in trades if t.meta["leg"] == "c2")
    risk = abs(c2.entry_price - c2.stop_loss)
    reward = abs(c2.take_profit - c2.entry_price)
    assert reward == pytest.approx(2 * risk, rel=1e-6)
    assert c2.direction == "long" and c2.take_profit > c2.entry_price > c2.stop_loss


def test_contracts_exit_independently():
    trades, ctx = run(series_with_pullback([100.2, 100.0, 100.1]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    c1 = next(t for t in trades if t.meta["leg"] == "c1")
    c2 = next(t for t in trades if t.meta["leg"] == "c2")
    # contract 1 takes its target long before contract 2
    assert c1.exit_time < c2.exit_time
    assert c1.exit_reason == "take_profit"


def test_no_limit_before_the_ny_open_and_no_overnight_carry():
    from backend.tests.test_session_liquidity_choch import concat
    from backend.core.tz import NY as NY_TZ

    day1 = series_with_pullback([])          # limits placed, price runs away: no fill
    day2 = build([106.0] * 4 + [100.0, 99.0] + [100.0] * 10, ny(2025, 7, 2, 8, 0))
    trades, ctx = run(concat(day1, day2), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert trades == [], "the limits die with the New York day"
    for t in trades:
        minutes = (t.entry_time + NY_TZ.offset(t.entry_time)) // 60 % 1440
        assert minutes >= 9 * 60 + 30
