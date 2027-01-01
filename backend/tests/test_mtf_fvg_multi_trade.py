"""mtf_fvg_multi_trade — daily cap, reuse policy, single position, fresh signal."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from zoneinfo import ZoneInfo

import pytest

from backend.backtesting.engine import BacktestEngine, BacktestRequest
import backend.backtesting.engine as engine_mod
from backend.core.types import BarSeries
from backend.execution.config import ExecutionConfig
from backend.strategies.mtf_fvg_multi_trade import MtfFvgMultiTrade
from backend.strategies import registry

NY = ZoneInfo("America/New_York")
BASE = {"fvg_mode": "deepest", "entry_method": "fvg_limit", "invalidation": "opposite",
        "swing_length": 3}


@pytest.fixture(scope="module")
def series() -> BarSeries:
    from backend.data.loaders.loader import load_series
    a = int(dt.datetime(2025, 6, 16, 9, tzinfo=NY).timestamp())
    b = int(dt.datetime(2025, 6, 27, 17, tzinfo=NY).timestamp())
    return load_series("MNQ", "1m", a, b)


def run(series, **params):
    original = engine_mod.load_series
    engine_mod.load_series = lambda *a, **k: series
    try:
        req = BacktestRequest(
            instrument="MNQ", timeframe="1m", start=int(series.ts[0]), end=int(series.ts[-1]),
            strategy_id="mtf_fvg_multi_trade", strategy_params={**BASE, **params},
            execution=ExecutionConfig(partial_targets=[(1.0, 0.5)], breakeven_at_r=1.0),
        )
        return BacktestEngine(req, collect_visuals=False).run()
    finally:
        engine_mod.load_series = original


def _per_day(trades):
    out = defaultdict(int)
    for t in trades:
        out[dt.datetime.fromtimestamp(t["entryTime"], NY).date()] += 1
    return out


def test_registered_and_defaults_match_the_study_baseline():
    cls = registry.get("mtf_fvg_multi_trade")
    assert cls is MtfFvgMultiTrade
    assert cls.PARAMS["fvg_mode"]["default"] == "deepest"
    assert cls.PARAMS["entry_method"]["default"] == "fvg_limit"
    assert cls.PARAMS["invalidation"]["default"] == "opposite"
    assert cls.PARAMS["max_trades_per_day"]["default"] == 0      # unlimited


def test_unlimited_configuration_has_no_cap(series):
    res = run(series, max_trades_per_day=0, fvg_reuse="existing")
    per_day = _per_day(res.trades)
    assert per_day, "the slice must produce trades"
    assert max(per_day.values()) >= 2, "unlimited config must allow several trades a day"


@pytest.mark.parametrize("cap", [1, 2, 3])
def test_daily_cap_is_never_exceeded(series, cap):
    res = run(series, max_trades_per_day=cap, fvg_reuse="existing")
    per_day = _per_day(res.trades)
    assert per_day, "the slice must produce trades"
    assert max(per_day.values()) <= cap


def test_cap_resets_on_a_new_new_york_day(series):
    res = run(series, max_trades_per_day=1, fvg_reuse="existing")
    days = sorted(_per_day(res.trades))
    assert len(days) >= 2, "the cap must reset on the next NY day"


def test_single_position_at_a_time(series):
    res = run(series, max_trades_per_day=0, fvg_reuse="existing")
    trades = sorted(res.trades, key=lambda t: t["entryTime"])
    for a, b in zip(trades, trades[1:]):
        assert b["entryTime"] >= a["exitTime"]


def test_a_limit_is_never_filled_without_a_fresh_confirmation(series):
    res = run(series, max_trades_per_day=0, fvg_reuse="existing")
    for t in res.trades:
        meta = t["meta"]
        assert meta["fvgRetestAt"] <= meta["confirmAt"] < t["entryTime"]
        assert meta["confirmType"] in ("choch", "bos")


def test_meta_tracks_the_daily_trade_number(series):
    res = run(series, max_trades_per_day=0, fvg_reuse="existing")
    per_day = defaultdict(list)
    for t in res.trades:
        per_day[dt.datetime.fromtimestamp(t["entryTime"], NY).date()].append(t)
    for day, trades in per_day.items():
        trades.sort(key=lambda t: t["entryTime"])
        numbers = [t["meta"]["dayTradeNo"] for t in trades]
        assert numbers == list(range(1, len(trades) + 1)), numbers
