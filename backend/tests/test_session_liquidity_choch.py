"""Session Liquidity + CHoCH: every rule of the strategy, on crafted bars.

The bars are built minute by minute in New York time so the grey sessions
(pre-market 08:00-09:30, or_15 09:30-09:45, ...) close exactly where the test
expects them to.  The strategy is driven through the real indicators and the
real execution engine: nothing is mocked.
"""
from __future__ import annotations

import numpy as np
import pytest
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.core.config import get_spec
from backend.core.types import BarSeries
from backend.execution.config import ExecutionConfig
from backend.execution.engine import ExecutionEngine
from backend.indicators import registry as indicator_registry
from backend.indicators.base import IndicatorContext
from backend.strategies import registry as strategy_registry
from backend.strategies.base import StrategyContext

NY = ZoneInfo("America/New_York")
WICK = 0.05


def ny(y: int, m: int, d: int, hh: int, mm: int) -> int:
    return int(datetime(y, m, d, hh, mm, tzinfo=NY).timestamp())


def build(closes: list[float], start_ts: int, step: int = 60) -> BarSeries:
    c = np.asarray(closes, dtype=float)
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) + WICK
    l = np.minimum(o, c) - WICK
    ts = start_ts + np.arange(len(c)) * step
    return BarSeries(ts, o, h, l, c, np.ones(len(c)), "1m", "MNQ")


def concat(a: BarSeries, b: BarSeries) -> BarSeries:
    return BarSeries(np.concatenate([a.ts, b.ts]), np.concatenate([a.open, b.open]),
                     np.concatenate([a.high, b.high]), np.concatenate([a.low, b.low]),
                     np.concatenate([a.close, b.close]), np.concatenate([a.volume, b.volume]),
                     "1m", "MNQ")


def run(series: BarSeries, strategy_id: str = "session_liquidity_choch", **params):
    """Same loop as the backtest engine, on a series built by the test."""
    cls = strategy_registry.get(strategy_id)
    strategy = cls(**params)
    spec = get_spec("MNQ")
    engine = ExecutionEngine(spec, ExecutionConfig(initial_balance=10_000.0))
    indicators = {}
    for key, decl in cls.INDICATORS.items():
        ind = indicator_registry.create(decl["id"], **(decl.get("params") or {}))
        ind.initialize(IndicatorContext("MNQ", "1m"))
        indicators[key] = ind
    ctx = StrategyContext(instrument="MNQ", timeframe="1m", engine=engine,
                          indicators=indicators, params=strategy.params)
    strategy.initialize(ctx)
    seen = 0
    # the strategy pushes its parameters into the indicators it declared
    for ind in indicators.values():
        ind.initialize(ind.ctx)
    for i in range(len(series)):
        bar = series.bar(i)
        ctx.bar, ctx.now, ctx.index = bar, bar.t, i
        for ind in indicators.values():
            ind.on_bar(bar, ind.ctx)
        engine.process_bar(bar, 60)
        strategy.on_bar(bar, ctx)
        for ind in indicators.values():
            ind.pop_new_events()
        # execution callbacks, exactly like the backtest engine does
        while seen < len(engine.events):
            ev = engine.events[seen]
            seen += 1
            if ev["type"] == "fill":
                strategy.on_order_filled(ev, ctx)
            elif ev["type"] == "trade_closed":
                strategy.on_trade_closed(ev, ctx)
    if len(series):
        engine.finalize(series.bar(len(series) - 1))
    return engine.trades, ctx


# ── scenarios ────────────────────────────────────────────────────────────
# pre-market 08:00-09:29 oscillating 99.5-100.5, then a drop below the session
# low at 09:30 (liquidity taken → bias BULLISH), then a rally that closes above
# the protected level (bullish CHoCH) and keeps going to the 2R target.
RANGE = [100.0] + [100.5, 100.2, 99.8, 99.5] * 15 + [99.6, 100.0, 100.4, 100.1] * 7 + [99.9, 99.8]
SWEEP_LOW = [99.2, 99.0, 98.6, 98.3, 98.0, 97.8, 97.6, 97.5]
RALLY_CHOCH = [97.9, 98.4, 99.0, 99.6, 100.1, 100.6, 101.0]
UP_TO_TP = [101.5, 102.5, 103.5, 104.5, 105.5, 106.5, 107.5, 108.5, 109.0] + [109.0] * 10

PRE_MARKET_ONLY = {"session_closes": ["09:30"], "swing_length": 2}


def scenario(extra: list[float] | None = None) -> BarSeries:
    path = RANGE + SWEEP_LOW + RALLY_CHOCH + UP_TO_TP + [102.5] * 30
    if extra:
        path = path + extra
    return build(path, ny(2025, 7, 1, 8, 0))


# ── 1. entries never happen before 09:30 NY ──────────────────────────────
def test_no_entry_before_the_ny_open():
    trades, ctx = run(scenario(), **PRE_MARKET_ONLY)
    assert trades, "the reference scenario must trade"
    for t in trades:
        minutes = (t.entry_time + _offset(t.entry_time)) // 60 % 1440
        assert minutes >= 9 * 60 + 30, "no entry before 09:30 New York"


def _offset(ts: int) -> int:
    from backend.core.tz import NY as NY_TZ
    return NY_TZ.offset(ts)


def test_a_signal_before_0930_is_ignored_even_with_a_stale_bias():
    """The previous day left a bias; a CHoCH at 08:10 must not be traded."""
    day1 = RANGE + SWEEP_LOW + [97.6, 97.5] * 30          # bias locked, no CHoCH
    series1 = build(day1, ny(2025, 7, 1, 8, 0))
    day2 = [97.5] * 5 + [98.0, 98.6, 99.2, 99.8, 100.4, 101.0, 101.6, 102.0] + [102.0] * 40
    series2 = build(day2, ny(2025, 7, 2, 8, 0))
    series = concat(series1, series2)
    trades, ctx = run(series, **PRE_MARKET_ONLY)
    assert trades == [], "nothing may be entered before 09:30 New York"
    # the trader is reset at midnight: the bias of yesterday is gone and the
    # CHoCH of 08:10 therefore has no bias to work with
    assert any(l["message"] == "daily reset" for l in ctx.logs)
    assert all(l.get("bias") != "BULLISH" for l in ctx.logs if l["message"] == "entry")


# ── 2. the bias is reset on every session close ──────────────────────────
def test_bias_is_reset_when_a_new_session_closes():
    # sweep + CHoCH of the pre-market cycle, then or_15 closes at 09:45:
    # the CHoCH printed afterwards cannot reuse the old bias
    path = RANGE + SWEEP_LOW + RALLY_CHOCH + [102.5] * 30
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)),
                      session_closes=["09:30", "09:45"], swing_length=2)
    assert trades, "the pre-market cycle must still be tradable"
    resets = [l for l in ctx.logs if l["message"] == "session close → bias reset"]
    assert resets, "a new session close must reset the bias"


def test_pending_setup_is_cancelled_by_the_next_session_close():
    """Sweep in the pre-market cycle, CHoCH only after or_15 closed → no trade."""
    # the rally starts at 09:45, i.e. after or_15 closed and reset the cycle
    tail = [97.6, 97.5] * 6                     # 09:30..09:41 stay below
    path = RANGE + SWEEP_LOW[:2] + tail + RALLY_CHOCH + UP_TO_TP + [102.5] * 10
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)),
                      session_closes=["09:30", "09:45"], swing_length=2)
    # the CHoCH belongs to the or_15 cycle, which never had its own sweep
    assert all(t.session != "pre_market" for t in trades)


# ── 3. no entry without a CHoCH ──────────────────────────────────────────
def test_no_entry_when_no_choch_ever_confirms():
    path = RANGE + SWEEP_LOW + [97.6, 97.5, 97.4, 97.3, 97.2, 97.1] * 8
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), **PRE_MARKET_ONLY)
    assert trades == []
    assert any(l["message"] == "bias" for l in ctx.logs)


# ── 4. sweep followed by a valid CHoCH → entry ──────────────────────────
def test_sweep_then_choch_enters_long():
    trades, ctx = run(scenario(), **PRE_MARKET_ONLY)
    assert len(trades) == 1
    t = trades[0]
    assert t.direction == "long"
    assert t.session == "pre_market"
    assert t.meta["bias"] == "BULLISH"
    assert t.sweep_time < t.choch_time <= t.entry_time
    # the stop sits under the protected level and the target is 2R away
    ref = t.meta["protectedLevel"]
    assert t.stop_loss == pytest.approx(ref - 2 * 0.25, abs=1e-6)
    risk = t.entry_price - t.stop_loss
    assert t.take_profit - t.entry_price == pytest.approx(2 * risk, rel=1e-6)
    assert t.exit_reason == "take_profit"
    assert t.r_multiple > 1.6          # 2R less the commissions


def test_risk_reward_is_two_by_default():
    trades, _ = run(scenario(), **PRE_MARKET_ONLY)
    t = trades[0]
    risk = abs(t.entry_price - t.stop_loss)
    reward = abs(t.take_profit - t.entry_price)
    assert reward / risk == pytest.approx(2.0, rel=1e-6)


# ── 5. a CHoCH against the bias is rejected ──────────────────────────────
def test_choch_against_the_bias_is_rejected():
    """Bias BULLISH (low swept), then a bearish CHoCH → refused."""
    path = (RANGE + SWEEP_LOW + RALLY_CHOCH + UP_TO_TP + [109.0] * 5
            + [107.0, 105.0, 103.0, 101.0, 99.0, 97.5, 96.5, 96.0] + [96.0] * 15)
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), **PRE_MARKET_ONLY)
    assert [t.direction for t in trades] == ["long"], "the counter CHoCH must not be sold"
    assert any(i["reason"] == "CHoCH against the bias" for i in ctx.ignores)


# ── 6. a BOS never triggers an entry ─────────────────────────────────────
def test_bos_never_triggers_an_entry():
    """A BOS after the sweep is not a CHoCH: nothing is taken."""
    path = RANGE + SWEEP_LOW + [97.5, 97.0, 96.5, 96.2, 96.0, 95.8, 95.5, 95.2] * 5
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)), **PRE_MARKET_ONLY)
    assert trades == [], "a BOS must never be traded"
    assert any(l["message"] == "bias" for l in ctx.logs)
    state = ctx.indicators["structure"].get_state()
    assert state["lastBos"] is not None, "the scenario must really produce a BOS"
    assert state["lastChoch"] is None, "and no CHoCH: nothing can confirm"


# ── 7. no look-ahead ─────────────────────────────────────────────────────
def test_no_look_ahead():
    full_series = scenario()
    full, _ = run(full_series, **PRE_MARKET_ONLY)
    assert full, "the reference scenario must trade"
    cut = int((full[0].entry_time - full_series.ts[0]) // 60) + 2
    prefix_trades, _ = run(build(list(full_series.close[:cut]), full_series.ts[0]),
                           **PRE_MARKET_ONLY)
    limit = full_series.ts[cut - 1]
    assert [t.entry_time for t in prefix_trades] == [
        t.entry_time for t in full if t.entry_time <= limit]
    for a, b in zip(prefix_trades, [t for t in full if t.entry_time <= limit]):
        assert a.entry_price == pytest.approx(b.entry_price)
        assert a.stop_loss == pytest.approx(b.stop_loss)


# ── 8. the sessions follow the DST switches ───────────────────────────────
@pytest.mark.parametrize("month,day,utc_offset", [(1, 15, 5), (7, 15, 4)])
def test_session_hours_are_new_york_time_all_year(month, day, utc_offset):
    """Pre-market always closes at 09:30 New York, in winter and in summer."""
    from backend.indicators import registry as ind_reg
    from backend.indicators.base import IndicatorContext
    from backend.core.tz import NY as NY_TZ

    start = ny(2025, month, day, 8, 0)
    series = build([100.0] * 100, start)
    assert NY_TZ.offset(series.ts[0]) == -utc_offset * 3600
    sess = ind_reg.create("sessions", pre_market_enabled=True, or_15_enabled=True,
                          or_30_enabled=True, ny_am_enabled=True,
                          asia_enabled=False, london_enabled=False)
    sess.initialize(IndicatorContext("MNQ", "1m"))
    closed_at = None
    for i in range(len(series)):
        sess.on_bar(series.bar(i), None)
        inst = sess.last_complete("pre_market")
        if inst is not None and closed_at is None:
            closed_at = series.ts[i]
    assert closed_at == ny(2025, month, day, 9, 30)


# ── 9. the session closing times are parameters ──────────────────────────
def test_session_closing_times_are_configurable():
    """09:55 and 11:00 behave exactly like the built-in closes."""
    series = build([100.0] * 200, ny(2025, 7, 1, 8, 0))          # 08:00 → 11:19
    _, ctx = run(series, session_closes=["09:30", "09:55", "11:00"], swing_length=2)
    closed = [(l["session"], l["time"]) for l in ctx.logs
              if l["message"] == "session close → bias reset"]
    assert closed == [("pre_market", ny(2025, 7, 1, 9, 30)),
                      ("s0955", ny(2025, 7, 1, 9, 55)),
                      ("s1100", ny(2025, 7, 1, 11, 0))]


# ── 10. no re-entry after a stop before another session is swept ─────────
def test_no_reentry_after_a_stop_in_the_same_session_cycle():
    path = (RANGE + SWEEP_LOW + RALLY_CHOCH
            + [96.5, 96.0, 95.5, 95.0, 94.0, 93.5]                  # stop hit
            + [94.5, 95.5, 96.5, 97.5, 98.5, 99.5, 100.5, 101.5, 102.5, 103.0]
            + [103.0] * 10)
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)),
                      max_entries_per_session=5, **PRE_MARKET_ONLY)
    assert [t.exit_reason for t in trades] == ["stop_loss"]
    assert any(i["reason"] == "after a stop loss: waiting for a sweep of another session"
               for i in ctx.ignores)
    assert any(l["message"] == "exit" and l.get("reason") == "stop_loss" for l in ctx.logs)


# ── 11. after a take profit, nothing before the next day ─────────────────
def test_no_entry_on_the_same_day_after_a_take_profit():
    path = (RANGE + SWEEP_LOW + RALLY_CHOCH + UP_TO_TP
            + [109.5, 110.0, 110.5]                                  # sweep of the 10:00 high
            + [109.0, 107.0, 105.0, 103.0, 101.0, 99.0, 97.0, 95.0, 94.0, 93.0]
            + [93.0] * 10)
    trades, ctx = run(build(path, ny(2025, 7, 1, 8, 0)),
                      session_closes=["09:30", "10:00"], swing_length=2)
    assert [t.exit_reason for t in trades] == ["take_profit"], "only the first trade"
    assert any(i["reason"] == "after a take profit: no entry before the next day"
               for i in ctx.ignores)
    assert any(l["message"] == "exit" and l.get("reason") == "take_profit" for l in ctx.logs)
