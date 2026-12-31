"""FVG 5m + CHoCH 1m — module contract and smoke test."""
from __future__ import annotations

import numpy as np

from backend.backtesting.engine import BacktestEngine, BacktestRequest
from backend.execution.config import ExecutionConfig
from backend.strategies.fvg_choch_mtf import FvgChochMtf
from backend.strategies import registry

T0 = 1_750_000_000


def test_strategy_is_registered_with_the_documented_parameters():
    assert registry.get("fvg_choch_mtf") is FvgChochMtf
    for name in ("fvg_timeframe", "choch_timeframe", "htf_timeframe", "swing_length",
                 "freshness", "min_fvg_points", "risk_reward", "sl_buffer_ticks",
                 "require_sweep", "displacement", "displacement_atr",
                 "max_wait_minutes", "session", "risk_per_trade",
                 "max_trades_per_fvg", "max_positions"):
        assert name in FvgChochMtf.PARAMS, name


def test_timeframe_parameters_drive_the_indicator_declarations():
    strat = FvgChochMtf(fvg_timeframe="15m", htf_timeframe="1h", use_htf_bias=True)
    decl = type(strat).INDICATORS
    assert decl["fvg"]["timeframe"] == "15m"
    assert decl["htf"]["timeframe"] == "1h"
    # optional indicators are only declared when their filter is on
    assert "sweeps" not in decl
    strat2 = FvgChochMtf(require_sweep=True, displacement="new_fvg")
    assert "sweeps" in type(strat2).INDICATORS
    assert "fvg1" in type(strat2).INDICATORS
    FvgChochMtf()          # back to the defaults for the other tests


def _series(n=6000):
    rng = np.random.default_rng(11)
    closes = 20_000 + np.cumsum(rng.normal(0, 3, n))
    opens = np.concatenate([[closes[0]], closes[:-1]])
    highs = np.maximum(opens, closes) + rng.uniform(0.5, 3, n)
    lows = np.minimum(opens, closes) - rng.uniform(0.5, 3, n)
    ts = T0 + np.arange(n) * 60
    return ts, opens, highs, lows, closes


def test_engine_runs_the_strategy_without_look_ahead():
    from backend.core.types import BarSeries
    import backend.backtesting.engine as engine_mod

    ts, o, h, l, c = _series()
    series = BarSeries(ts, o, h, l, c, np.ones(len(ts)), "1m", "TEST")
    original = engine_mod.load_series
    engine_mod.load_series = lambda *a, **k: series
    try:
        req = BacktestRequest(instrument="MNQ", timeframe="1m",
                              start=int(ts[0]), end=int(ts[-1]),
                              strategy_id="fvg_choch_mtf",
                              strategy_params={"freshness": "any", "risk_reward": 1.0,
                                               "swing_length": 2},
                              execution=ExecutionConfig())
        res = BacktestEngine(req, collect_visuals=False).run()
    finally:
        engine_mod.load_series = original
    assert res.bars == len(ts)
    # every trade must be entered after the bar that confirmed its signal
    for t in res.trades:
        assert t["entryTime"] > t["meta"]["chochTime"]
        assert t["stopLoss"] != t["entryPrice"]
