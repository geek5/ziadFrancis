"""Backtesting engine: order of events, determinism, cancellation, warm-up."""
from __future__ import annotations

import numpy as np
import pytest

from backend.backtesting.engine import BacktestEngine, BacktestRequest
from backend.core.types import BarSeries
from backend.execution.config import ExecutionConfig
from backend.strategies.base import BaseStrategy

from .conftest import make_walk

T0 = 1_750_000_000
STEP = 15


class EntryProbe(BaseStrategy):
    """Buys every N bars and records what it saw — used to verify causality."""

    id = "test_entry_probe"
    name = "Test probe"
    version = "0.0.1"
    PARAMS = {"every": {"default": 12, "type": "number", "label": "every"}}
    INDICATORS = {"structure": {"id": "market_structure", "params": {"swing_length": 3}}}

    def initialize(self, context):
        super().initialize(context)
        context.set("seen", [])

    def on_bar(self, bar, ctx):
        ctx.get("seen").append((bar.t, bar.c))
        if ctx.in_position:
            return
        if ctx.index % int(ctx.params["every"]) == 0 and ctx.index > 5:
            ctx.buy(1.0, stop_loss=bar.c - 2.0, take_profit=bar.c + 2.0,
                    reason="probe", meta={"signalBar": bar.t, "signalClose": bar.c})


def run(series: BarSeries, **overrides):
    req = BacktestRequest(
        instrument=series.instrument, timeframe=series.timeframe,
        strategy_id="test_entry_probe",
        strategy_params=overrides.pop("strategy_params", {}),
        execution=ExecutionConfig(commission_per_contract=0.0, slippage_ticks=0.0,
                                  spread_ticks=0.0, initial_balance=10_000),
        **overrides,
    )
    return BacktestEngine(req, collect_visuals=False).run()


@pytest.fixture
def series(monkeypatch) -> BarSeries:
    s = make_walk(400, seed=5, start=T0, step=STEP)
    monkeypatch.setattr("backend.backtesting.engine.load_series",
                        lambda *a, **k: s)
    return s


def test_entry_happens_at_the_next_bar_open(series):
    res = run(series)
    assert res.trades
    index_of = {int(series.ts[i]): i for i in range(len(series))}
    for trade in res.trades:
        signal_ts = trade["meta"]["signalBar"]
        i = index_of[signal_ts]
        assert trade["entryTime"] == int(series.ts[i + 1]), "filled on the next bar"
        assert trade["entryPrice"] == pytest.approx(float(series.open[i + 1]))


def test_a_truncated_series_produces_the_same_trades(monkeypatch):
    """No look-ahead: past signals must not change when the future is removed."""
    full_series = make_walk(400, seed=9, start=T0, step=STEP)
    cut = 260
    truncated = full_series.slice(0, cut)

    monkeypatch.setattr("backend.backtesting.engine.load_series", lambda *a, **k: full_series)
    full = run(full_series)
    monkeypatch.setattr("backend.backtesting.engine.load_series", lambda *a, **k: truncated)
    prefix = run(truncated)

    limit = int(truncated.ts[-1])

    def entered(res):
        return [(t["entryTime"], round(t["entryPrice"], 4))
                for t in res.trades if t["entryTime"] <= limit]

    def closed(res):
        return [(t["exitTime"], round(t["exitPrice"], 4), round(t["dollars"], 4))
                for t in res.trades if t["exitTime"] < limit - STEP]

    assert entered(prefix) == entered(full), "entries must not depend on the future"
    assert closed(prefix) == closed(full), "closed trades must be identical"


def test_the_same_request_gives_the_same_result(series):
    a = run(series)
    b = run(series)
    assert [t["entryTime"] for t in a.trades] == [t["entryTime"] for t in b.trades]
    assert a.statistics["netProfit"] == b.statistics["netProfit"]
    assert a.statistics["trades"] == b.statistics["trades"]


def test_warmup_suppresses_early_trading(series):
    res = run(series, warmup_bars=100)
    assert all(t["entryTime"] >= int(series.ts[100]) for t in res.trades)


def test_cancellation_stops_the_run(series):
    state = {"n": 0}

    def cancel():
        state["n"] += 1
        return state["n"] > 1

    req = BacktestRequest(instrument="MNQ", timeframe="15s", strategy_id="test_entry_probe",
                          execution=ExecutionConfig())
    res = BacktestEngine(req, cancel=cancel, collect_visuals=False).run()
    assert res.cancelled is True
    assert res.bars < 400 or res.bars == 0


def test_progress_reaches_100(series):
    seen: list[float] = []
    req = BacktestRequest(instrument="MNQ", timeframe="15s", strategy_id="test_entry_probe",
                          execution=ExecutionConfig())
    BacktestEngine(req, progress=seen.append, collect_visuals=False).run()
    assert seen and max(seen) == pytest.approx(100.0)


def test_equity_curve_covers_every_bar(series):
    res = run(series)
    assert len(res.equity_curve) >= len(series) - 1
    assert res.equity_curve[0]["time"] == int(series.ts[0])


def test_session_strategy_runs_on_synthetic_data(monkeypatch):
    s = make_walk(1500, seed=21, start=T0, step=STEP)
    monkeypatch.setattr("backend.backtesting.engine.load_series", lambda *a, **k: s)
    req = BacktestRequest(instrument="MNQ", timeframe="15s",
                          strategy_id="session_liquidity", strategy_params={})
    res = BacktestEngine(req, collect_visuals=False).run()
    assert res.bars == len(s)
    assert res.statistics["trades"] == len(res.trades)
    for t in res.trades:
        assert t["stopLoss"] is not None and t["takeProfit"] is not None
        assert t["liquidityLevels"], "a session-liquidity trade must name its level"
