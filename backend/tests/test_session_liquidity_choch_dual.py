"""Session Liquidity + CHoCH, dual limit variant: the two limit entries, their
take profits and the shared structural stop.

Same crafted series as the v2 tests (imported helpers), same real indicators
and execution engine.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.tests.test_session_liquidity_choch import (
    NY,
    PRE_MARKET_ONLY,
    RANGE,
    RALLY_CHOCH,
    SWEEP_LOW,
    build,
    ny,
    run,
    scenario,
)

STRATEGY = "session_liquidity_choch_dual"

TICK = 0.25
BUFFER = 2 * TICK          # sl_buffer_ticks = 2


def hhmm(ts: int) -> str:
    return datetime.fromtimestamp(ts, NY).strftime("%H:%M")


def with_pullback(pull: list[float]):
    path = RANGE + SWEEP_LOW + RALLY_CHOCH + pull + [101.0, 102.0, 103.0, 104.0] + [104.0] * 10
    return build(path, ny(2025, 7, 1, 8, 0))


# ── the two limit levels ──────────────────────────────────────────────────
def test_two_limits_are_placed_on_the_confirmation_candle():
    trades, ctx = run(scenario(), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert trades == [], "price never comes back: a limit is not a market order"
    dual = ctx.get("dual")
    assert dual is not None
    entry1, entry2 = dual["entry1"], dual["entry2"]
    tp1, tp2, stop = dual["tp1"], dual["tp2"], dual["stop"]
    # Entry 1 = low of the candle, TP1 = high of the candle
    assert entry1 > entry2, "Entry 2 sits deeper, at 50 % towards the swing low"
    assert tp1 > entry1
    # Entry 2 = 50 % between the candle high and the swing lower low
    swing_ll = dual["stop"] + BUFFER
    assert entry2 == pytest.approx((tp1 + swing_ll) / 2, abs=1e-9)
    # TP2 = 1:1 from Entry 2 (same distance as the stop)
    assert tp2 - entry2 == pytest.approx(entry2 - stop, abs=1e-9)
    assert ctx.get("placed") == 2 and ctx.get("filled") == 0


# ── a limit that price does not revisit is never filled ───────────────────
def test_limit_is_only_filled_if_price_comes_back():
    # the pull-back stops above Entry 2 → only leg1 fills
    trades, ctx = run(with_pullback([100.2, 100.0, 100.1]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    assert [t.meta["leg"] for t in trades] == ["leg1"]
    assert ctx.get("placed") == 2 and ctx.get("filled") == 1

    # a deeper pull-back reaches Entry 2 → both legs fill
    trades2, ctx2 = run(with_pullback([100.0, 99.0, 98.8, 99.5]), strategy_id=STRATEGY,
                        **PRE_MARKET_ONLY)
    assert sorted(t.meta["leg"] for t in trades2) == ["leg1", "leg2"]
    assert ctx2.get("filled") == 2


# ── each leg carries its own target, both share the structural stop ───────
def test_legs_are_independent_with_their_own_take_profit():
    trades, ctx = run(with_pullback([100.0, 99.0, 98.8, 99.5]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    by_leg = {t.meta["leg"]: t for t in trades}
    leg1, leg2 = by_leg["leg1"], by_leg["leg2"]
    assert leg1.stop_loss == pytest.approx(leg2.stop_loss), "same structural stop"
    assert leg1.take_profit != leg2.take_profit
    dual = ctx.get("dual")
    assert leg1.take_profit == pytest.approx(dual["tp1"])
    assert leg2.take_profit == pytest.approx(dual["tp2"])


# ── no retroactive execution: a fill only happens after the signal candle ─
def test_no_fill_before_the_confirmation_candle():
    trades, ctx = run(with_pullback([100.0, 99.0, 98.8, 99.5]), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    signal_time = ctx.get("dual")["time"]
    for t in trades:
        assert t.entry_time > signal_time, "the limits fill on a later candle only"
        assert t.meta["chochTime"] == signal_time
        assert t.sweep_time < t.meta["chochTime"]


# ── bearish mirror ────────────────────────────────────────────────────────
def test_bearish_setup_places_sell_limits():
    up = [100.9, 101.2, 101.0, 100.6, 100.4, 100.7, 100.3, 100.0, 100.2, 99.8, 100.0,
          99.6, 99.8, 99.4, 99.6, 99.2, 99.4, 99.0, 99.2, 98.9]
    path = RANGE + up + [98.6, 98.2, 97.8, 97.4, 97.0, 96.6]
    # bounce back up to the sell limits
    path = path + [97.6, 98.6, 99.4, 100.2, 100.8] + [100.8] * 10
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    dual = ctx.get("dual")
    assert dual and dual["direction"] == "bearish"
    assert dual["entry1"] < dual["entry2"] < dual["stop"]
    assert dual["tp1"] < dual["entry1"]
    assert dual["entry2"] - dual["tp2"] == pytest.approx(dual["stop"] - dual["entry2"], abs=1e-9)
    for t in trades:
        assert t.direction == "short"
        assert t.stop_loss > t.entry_price > t.take_profit


# ── a new session close cancels the limits that were not filled ───────────
def test_unfilled_limits_are_cancelled_by_the_next_session_close():
    path = (RANGE + SWEEP_LOW + RALLY_CHOCH + [101.0, 102.0, 103.0, 104.0] + [104.0] * 40)
    series = build(path, ny(2025, 7, 1, 8, 0))
    trades, ctx = run(series, strategy_id=STRATEGY,
                      session_closes=["09:30", "10:00"], swing_length=2)
    assert trades == []
    assert any(l["message"] == "pending limits cancelled by the session close"
               for l in ctx.logs)


# ── the trader is reset every day: nothing survives the night ─────────────
def test_pending_limits_are_cancelled_at_the_daily_reset():
    from backend.tests.test_session_liquidity_choch import concat

    day1 = scenario()                       # limits placed at 09:44, never filled
    day2 = build([102.0] * 4 + [100.0, 99.0, 98.0, 99.5] + [100.0] * 10,
                 ny(2025, 7, 2, 8, 0))
    trades, ctx = run(concat(day1, day2), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert trades == [], "a limit cannot fill the next morning before 09:30"
    assert any(l["message"] == "daily reset" for l in ctx.logs)
    assert ctx.get("placed") == 2 and ctx.get("filled") == 0


def test_no_trade_before_the_new_york_open_on_any_day():
    from backend.tests.test_session_liquidity_choch import concat

    day1 = scenario()
    day2 = build([102.0] * 4 + [100.0, 99.0, 98.0, 99.5] + [100.0] * 10,
                 ny(2025, 7, 2, 8, 0))
    trades, _ = run(concat(day1, day2), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    from backend.core.tz import NY as NY_TZ
    for t in trades:
        minutes = (t.entry_time + NY_TZ.offset(t.entry_time)) // 60 % 1440
        assert minutes >= 9 * 60 + 30, "no entry before 09:30 New York"
