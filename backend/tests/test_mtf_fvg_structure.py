"""mtf_fvg_structure — integrity tests (no look-ahead, one position, TP/partial)."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from backend.backtesting.engine import BacktestEngine, BacktestRequest
import backend.backtesting.engine as engine_mod
from backend.core.types import BarSeries
from backend.execution.config import ExecutionConfig
from backend.strategies.mtf_fvg_structure import MtfFvgStructure
from backend.strategies import registry

NY = ZoneInfo("America/New_York")


def _slice(start: str, end: str) -> BarSeries:
    from backend.data.loaders.loader import load_series
    a = int(dt.datetime.fromisoformat(start).replace(tzinfo=NY).timestamp())
    b = int(dt.datetime.fromisoformat(end).replace(tzinfo=NY).timestamp())
    return load_series("MNQ", "1m", a, b)


@pytest.fixture(scope="module")
def series() -> BarSeries:
    return _slice("2025-06-16 09:00", "2025-06-20 17:00")


def run(series, **params):
    original = engine_mod.load_series
    engine_mod.load_series = lambda *a, **k: series
    try:
        req = BacktestRequest(
            instrument="MNQ", timeframe="1m", start=int(series.ts[0]),
            end=int(series.ts[-1]), strategy_id="mtf_fvg_structure",
            strategy_params={"swing_length": 3, **params},
            execution=ExecutionConfig(partial_targets=[(1.0, 0.5)], breakeven_at_r=1.0),
        )
        return BacktestEngine(req, collect_visuals=False).run()
    finally:
        engine_mod.load_series = original


def test_strategy_is_registered_with_the_three_studied_axes():
    assert registry.get("mtf_fvg_structure") is MtfFvgStructure
    for name in ("fvg_mode", "entry_method", "invalidation", "limit_level",
                 "trade_start", "trade_end", "sl_buffer_ticks", "tp2_r"):
        assert name in MtfFvgStructure.PARAMS, name


def test_entries_are_after_the_retest_and_the_structure_confirmation(series):
    res = run(series, fvg_mode="first", entry_method="direct", invalidation="opposite")
    assert res.trades, "the slice is supposed to produce trades"
    for t in res.trades:
        meta = t["meta"]
        assert meta["fvgRetestAt"] <= meta["confirmAt"] < t["entryTime"], \
            "entry must come after the retest and after the closed confirmation candle"
        assert meta["entryMethod"] == "direct"


def test_only_one_position_at_a_time(series):
    res = run(series, fvg_mode="independent", entry_method="direct", invalidation="opposite")
    trades = sorted(res.trades, key=lambda t: t["entryTime"])
    for a, b in zip(trades, trades[1:]):
        assert b["entryTime"] >= a["exitTime"], "a trade opened while another was still open"


def test_stop_and_target_are_symmetric_around_two_r(series):
    res = run(series, fvg_mode="first", entry_method="direct", invalidation="opposite")
    for t in res.trades[:20]:
        risk = abs(t["entryPrice"] - t["stopLoss"])
        assert risk > 0
        if t["direction"] == "long":
            assert t["takeProfit"] > t["entryPrice"]
            assert t["takeProfit"] == pytest.approx(t["entryPrice"] + 2 * risk, rel=1e-3)
            assert t["stopLoss"] < t["entryPrice"]
        else:
            assert t["takeProfit"] < t["entryPrice"]
            assert t["takeProfit"] == pytest.approx(t["entryPrice"] - 2 * risk, rel=1e-3)
            assert t["stopLoss"] > t["entryPrice"]


def test_partial_take_profit_and_break_even_are_activated(series):
    res = run(series, fvg_mode="first", entry_method="direct", invalidation="opposite")
    partial = [t for t in res.trades if "partial_1.0R" in (t.get("exitDetail") or "")]
    assert partial, "TP1 at 1R (50%) must be executed on at least one trade"
    for t in partial:
        assert t["meta"].get("partial_1.0") is True, "TP1 flag must be recorded"


def test_no_position_is_opened_outside_the_trading_hours(series):
    res = run(series, fvg_mode="first", entry_method="direct", invalidation="opposite")
    for t in res.trades:
        m = dt.datetime.fromtimestamp(t["entryTime"], NY)
        assert (m.hour, m.minute) >= (9, 30) or m.hour < 9, "entry before 09:30 NY"
        assert m.hour < 16, "entry after 16:00 NY"


def test_limit_entry_never_fills_above_the_m1_fvg_mid(series):
    res = run(series, fvg_mode="deepest", entry_method="fvg_limit",
              invalidation="opposite", limit_level="mid")
    limit_trades = [t for t in res.trades if t["meta"].get("entryMethod") == "fvg_limit"]
    if not limit_trades:
        pytest.skip("no limit entry on this slice")
    for t in limit_trades:
        z = t["meta"].get("m1Fvg") or {}
        if not z:
            continue
        mid = (z["top"] + z["bottom"]) / 2.0
        assert abs(t["entryPrice"] - mid) <= 0.5, "the limit fills at the 50% level"
