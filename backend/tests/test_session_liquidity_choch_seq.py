"""Session Liquidity + CHoCH *sequence* variant: a CHoCH only counts when the
confirmed Higher High (bearish) / Lower Low (bullish) came before it.

The bars come from the crafted series of the v2 test module (same helper, same
scenarios) so both strategies are exercised on identical data.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.core.tz import NY as NY_TZ
from backend.tests.test_session_liquidity_choch import (
    NY,
    PRE_MARKET_ONLY,
    RANGE,
    build,
    concat,
    ny,
    run,
    scenario,
)

STRATEGY = "session_liquidity_choch_seq"


def hhmm(ts: int) -> str:
    return datetime.fromtimestamp(ts, NY).strftime("%H:%M")


def messages(ctx) -> list[str]:
    return [l["message"] for l in ctx.logs]


# ── the reference scenario has a confirmed LL before the bullish CHoCH ──
def test_bullish_choch_with_a_confirmed_ll_enters_long():
    trades, ctx = run(scenario(), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert len(trades) == 1
    t = trades[0]
    assert t.direction == "long"
    assert t.meta["bias"] == "BULLISH"
    # the LL is confirmed before the CHoCH, and the CHoCH is the break itself
    log = [l for l in ctx.logs if l["message"] == "structure: LL confirmed"]
    choch = [l for l in ctx.logs if l["message"] == "CHoCH confirmed"]
    assert log and choch
    assert log[0]["time"] < choch[0]["time"]
    assert t.sweep_time < t.choch_time <= t.entry_time
    # structural stop + 2R target
    ref = t.meta["protectedLevel"]
    assert t.stop_loss == pytest.approx(ref - 2 * 0.25, abs=1e-6)
    risk = t.entry_price - t.stop_loss
    assert t.take_profit - t.entry_price == pytest.approx(2 * risk, rel=1e-6)


# ── mirror: HH confirmed, then the protected swing low breaks ────────────
def test_bearish_choch_with_a_confirmed_hh_enters_short():
    up = [100.9, 101.2, 101.0, 100.6, 100.4, 100.7, 100.3, 100.0, 100.2, 99.8, 100.0,
          99.6, 99.8, 99.4, 99.6, 99.2, 99.4, 99.0, 99.2, 98.9]
    path = RANGE + up + [98.6, 98.2, 97.8, 97.4, 97.0, 96.6] + [96.6] * 10
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    assert len(trades) == 1
    t = trades[0]
    assert t.direction == "short"
    assert t.meta["bias"] == "BEARISH"
    hh_log = [l for l in ctx.logs if l["message"] == "structure: HH confirmed"]
    assert hh_log and hh_log[0]["time"] < t.choch_time
    assert t.stop_loss > t.entry_price > t.take_profit
    risk = t.stop_loss - t.entry_price
    assert t.entry_price - t.take_profit == pytest.approx(2 * risk, rel=1e-6)


# ── a CHoCH printed before the LL is confirmed is ignored ────────────────
def test_choch_without_the_confirmed_ll_is_rejected():
    fast = [98.6, 99.8, 100.6]
    path = RANGE + [99.2, 99.0, 98.6][:3] + fast + [101.0, 102.0, 103.0] + [103.0] * 10
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), strategy_id=STRATEGY,
                      **PRE_MARKET_ONLY)
    assert trades == [], "the break without a confirmed LL must not be traded"
    assert any("no confirmed LL" in m for m in messages(ctx))
    assert any(i["reason"].startswith("structure sequence not respected")
               for i in ctx.ignores)
    # the LL does appear, but only after the break: too late
    kinds = messages(ctx)
    assert kinds.count("CHoCH rejected: no confirmed LL before the break") == 1


# ── the sequence restarts at every session close ─────────────────────────
def test_sequence_is_reset_on_a_session_close():
    trades, ctx = run(scenario(), strategy_id=STRATEGY,
                      session_closes=["09:30", "09:45"], swing_length=2)
    # the entry of the pre-market cycle happens before 09:45; afterwards the
    # flags start again from zero
    anchors = [l for l in ctx.logs if l["message"] == "session close → bias reset"]
    assert len(anchors) >= 1
    for t in trades:
        assert t.session != "s0955"


# ── the rest of the v2 rules still apply ─────────────────────────────────
def test_no_entry_before_0930_and_no_look_ahead():
    trades, ctx = run(scenario(), strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    assert trades
    for t in trades:
        assert (t.entry_time + NY_TZ.offset(t.entry_time)) // 60 % 1440 >= 570

    full_series = scenario()
    cut = int((trades[0].entry_time - full_series.ts[0]) // 60) + 2
    prefix, _ = run(build(list(full_series.close[:cut]), full_series.ts[0]),
                    strategy_id=STRATEGY, **PRE_MARKET_ONLY)
    limit = full_series.ts[cut - 1]
    assert [t.entry_time for t in prefix] == [
        t.entry_time for t in trades if t.entry_time <= limit]
